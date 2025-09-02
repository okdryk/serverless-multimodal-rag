import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import { BaseLambda } from '../constructs/base-lambda';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambdaEventSources from 'aws-cdk-lib/aws-lambda-event-sources';
import * as stepfunctions from 'aws-cdk-lib/aws-stepfunctions';
import * as eventsources from 'aws-cdk-lib/aws-lambda-event-sources';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';

export interface UploadAndEmbeddingConstructProps {
    region: string;
    account: string;
    appPrefix: string;
    documentBucket: s3.IBucket;
    userContentTable: dynamodb.ITable;
    taskStatusTable: dynamodb.ITable;
    textMaxChunkingSize: string;
    embeddingModelId: string;
    generateCaptionModelId: string;
    api: apigateway.RestApi
    authorizer: apigateway.CognitoUserPoolsAuthorizer;
}

export class UploadAndEmbeddingConstruct extends Construct {

    constructor(scope: Construct, id: string, props: UploadAndEmbeddingConstructProps) {
        super(scope, id);

        const textChunkDLQ = new sqs.Queue(this, 'TextChunkDLQ', {
            queueName: `${props.appPrefix}-TextChunkDLQ`,
            retentionPeriod: cdk.Duration.seconds(86400),
            visibilityTimeout: cdk.Duration.seconds(180),
            receiveMessageWaitTime: cdk.Duration.seconds(20),
        });

        const textChunkQueue = new sqs.Queue(this, 'TextChunkQueue', {
            queueName: `${props.appPrefix}-TextChunkQueue`,
            visibilityTimeout: cdk.Duration.seconds(300),
            retentionPeriod: cdk.Duration.seconds(3600),
            receiveMessageWaitTime: cdk.Duration.seconds(20),
            deadLetterQueue: {
                maxReceiveCount: 3,
                queue: textChunkDLQ,
            },
        });

        textChunkQueue.addToResourcePolicy(
            new iam.PolicyStatement({
                sid: 'AllowSecureTransportOnly',
                effect: iam.Effect.DENY,
                principals: [new iam.AnyPrincipal()],
                actions: ['sqs:*'],
                resources: [textChunkQueue.queueArn],
                conditions: {
                    Bool: {
                        'aws:SecureTransport': 'false',
                    },
                },
            }),
        );

        const imageCaptionDLQ = new sqs.Queue(this, 'ImageCaptionDLQ', {
            queueName: `${props.appPrefix}-ImageCaptionDLQ`,
            retentionPeriod: cdk.Duration.seconds(86400),
            visibilityTimeout: cdk.Duration.seconds(180),
            receiveMessageWaitTime: cdk.Duration.seconds(20),
        });

        const imageCaptionQueue = new sqs.Queue(this, 'ImageCaptionQueue', {
            queueName: `${props.appPrefix}-ImageCaptionQueue`,
            visibilityTimeout: cdk.Duration.seconds(300),
            retentionPeriod: cdk.Duration.seconds(3600),
            receiveMessageWaitTime: cdk.Duration.seconds(20),
            deadLetterQueue: {
                maxReceiveCount: 3,
                queue: imageCaptionDLQ,
            },
        });

        imageCaptionQueue.addToResourcePolicy(
            new iam.PolicyStatement({
                sid: 'AllowSecureTransportOnly',
                effect: iam.Effect.DENY,
                principals: [new iam.AnyPrincipal()],
                actions: ['sqs:*'],
                resources: [imageCaptionQueue.queueArn],
                conditions: {
                    Bool: {
                        'aws:SecureTransport': 'false',
                    },
                },
            }),
        );


        const uploadTimeoutFunction = new BaseLambda(this, 'UploadTimeoutFunction', {
            entry: 'lambda/file_upload/upload_timeout',
            timeout: cdk.Duration.seconds(60),
            memorySize: 512,
            additionalEnvironment: {
                REGION: props.region,
                USER_CONTENT_TABLE: props.userContentTable.tableName,
                BUCKET: props.documentBucket.bucketName
            },
        });
        props.documentBucket.grantDelete(uploadTimeoutFunction);
        props.documentBucket.grantRead(uploadTimeoutFunction);
        props.userContentTable.grantReadWriteData(uploadTimeoutFunction);

        const invokeUploadTimeoutFunctionRole = new iam.Role(this, 'InvokeUploadTimeoutFunctionRole', {
            assumedBy: new iam.ServicePrincipal('scheduler.amazonaws.com'),
            description: 'Allows EventBridge Scheduler to invoke LambdaB',
        })
        uploadTimeoutFunction.grantInvoke(invokeUploadTimeoutFunctionRole);

        const generatePresignedUrlFunction = new BaseLambda(this, 'GeneratePresignedUrlFunction', {
            entry: 'lambda/file_upload/generate_presigned_url',
            memorySize: 512,
            timeout: cdk.Duration.seconds(300),
            additionalEnvironment: {
                BUCKET: props.documentBucket.bucketName,
                REGION: props.region,
                USER_CONTENT_TABLE: props.userContentTable.tableName,
                MAX_FILE_SIZE: (1 * 1024 * 1024 * 1024).toString(), // 1GB
                TIMEOUT_LAMBDA: uploadTimeoutFunction.functionArn,
                TIMEOUT_LAMBDA_INVOKE_ROLE: invokeUploadTimeoutFunctionRole.roleArn
            },
        });
        props.documentBucket.grantReadWrite(generatePresignedUrlFunction);
        props.userContentTable.grantReadWriteData(generatePresignedUrlFunction);
        generatePresignedUrlFunction.addToRolePolicy(new iam.PolicyStatement({
            actions: ['scheduler:CreateSchedule'],
            resources: [`arn:aws:scheduler:${props.region}:${props.account}:schedule/default/*`],
        }));
        generatePresignedUrlFunction.addToRolePolicy(new iam.PolicyStatement({
            actions: ['iam:PassRole'],
            resources: [invokeUploadTimeoutFunctionRole.roleArn],
        }));

        const upload = props.api.root.addResource('upload');
        const presignedUrl = upload.addResource('presigned-url');
        presignedUrl.addMethod('POST', new apigateway.LambdaIntegration(generatePresignedUrlFunction), {
            authorizer: props.authorizer,
            authorizationType: apigateway.AuthorizationType.COGNITO
        });


        const chunkingModuleslayer = new lambda.LayerVersion(this, 'ChunkingModulesLayer', {
            code: lambda.Code.fromAsset('lambda/file_embedding/chunker/chunker_modules_layer.zip'),
            compatibleRuntimes: [lambda.Runtime.PYTHON_3_11],
            description: 'Chunking Modules Layer',
            layerVersionName: `${props.appPrefix}-ChunkingModulesLayer`,
        })

        const chunkingFunction = new BaseLambda(this, 'chunkingFunction', {
            entry: 'lambda/file_embedding/chunker',
            memorySize: 1024,
            timeout: cdk.Duration.seconds(900),
            ephemeralStorageSize: cdk.Size.mebibytes(10240),
            additionalEnvironment: {
                REGION: props.region,
                BUCKET: props.documentBucket.bucketName,
                QUEUE: textChunkQueue.queueUrl,
                MAX_CHUNK_SIZE: props.textMaxChunkingSize,
                TEXT_QUEUE: textChunkQueue.queueUrl,
                IMAGE_QUEUE: imageCaptionQueue.queueUrl
            },
            addiionalLayers: [chunkingModuleslayer]
        });

        props.documentBucket.grantReadWrite(chunkingFunction);
        chunkingFunction.addToRolePolicy(new iam.PolicyStatement({
            actions: ['sqs:SendMessage'],
            resources: [
                textChunkQueue.queueArn,
                imageCaptionQueue.queueArn
            ],
        }));


        const generateImageCaptionFunction = new BaseLambda(this, 'GenerateImageCaptionFunction', {
            entry: 'lambda/file_embedding/generate_image_caption',
            memorySize: 1024,
            timeout: cdk.Duration.seconds(300),
            ephemeralStorageSize: cdk.Size.mebibytes(5120),
            additionalEnvironment: {
                REGION: props.region,
                ACCOUNT: props.account,
                BUCKET: props.documentBucket.bucketName,
                MODEL_ID: props.generateCaptionModelId,
                MODEL_REGION: props.region,
                TEXT_QUEUE: textChunkQueue.queueUrl,
            },
        })

        props.documentBucket.grantRead(generateImageCaptionFunction);
        imageCaptionQueue.grantConsumeMessages(generateImageCaptionFunction);
        textChunkQueue.grantSendMessages(generateImageCaptionFunction);
        generateImageCaptionFunction.addToRolePolicy(new iam.PolicyStatement({
            effect: iam.Effect.ALLOW,
            actions: ['bedrock:InvokeModel'],
            resources: [
                `arn:aws:bedrock:*::foundation-model/${props.generateCaptionModelId}`,
                `arn:aws:bedrock:*:${props.account}:inference-profile/apac.${props.generateCaptionModelId}`
            ],
        }));

        generateImageCaptionFunction.addEventSource(new lambdaEventSources.SqsEventSource(imageCaptionQueue, {
            batchSize: 5,
        }));


        const textEmbeddingAndStoreS3 = new BaseLambda(this, 'TextEmbeddingAndStoreS3', {
            entry: 'lambda/file_embedding/text_embedding_and_store_s3',
            memorySize: 512,
            timeout: cdk.Duration.seconds(300),
            ephemeralStorageSize: cdk.Size.mebibytes(1024),
            additionalEnvironment: {
                REGION: props.region,
                BUCKET: props.documentBucket.bucketName,
                MODEL_ID: props.embeddingModelId,
                MODEL_REGION: props.region,
                TASK_STATUS_TABLE: props.taskStatusTable.tableName,
                TTL_SECONDS: "21600",
            },
        });

        textChunkQueue.grantConsumeMessages(textEmbeddingAndStoreS3);
        props.documentBucket.grantWrite(textEmbeddingAndStoreS3);
        props.taskStatusTable.grantWriteData(textEmbeddingAndStoreS3);

        textEmbeddingAndStoreS3.addToRolePolicy(new iam.PolicyStatement({
            effect: iam.Effect.ALLOW,
            actions: ['bedrock:InvokeModel'],
            resources: [`arn:aws:bedrock:*::foundation-model/${props.embeddingModelId}`],
        }));

        textEmbeddingAndStoreS3.addEventSource(new lambdaEventSources.SqsEventSource(textChunkQueue, {
            batchSize: 10,
        }));

        const checkTextEmbeddingTaskGroupStatusFunction = new BaseLambda(this, 'checkTextEmbeddingTaskGroupStatusFunction', {
            entry: 'lambda/file_embedding/check_text_embedding_task_group_status',
            memorySize: 128,
            timeout: cdk.Duration.seconds(10),
            ephemeralStorageSize: cdk.Size.mebibytes(512),
            additionalEnvironment: {
                BUCKET: props.documentBucket.bucketName,
                MODEL_ID: props.embeddingModelId,
                MODEL_REGION: props.region,
                TASK_STATUS_TABLE: props.taskStatusTable.tableName,
            },
        });

        props.taskStatusTable.grantReadData(checkTextEmbeddingTaskGroupStatusFunction);

        const createIndexFunction = new BaseLambda(this, 'CreateIndexFunction', {
            entry: 'lambda/file_embedding/create_index',
            memorySize: 1024,
            timeout: cdk.Duration.seconds(900),
            ephemeralStorageSize: cdk.Size.mebibytes(5120),
            additionalEnvironment: {
                BUCKET: props.documentBucket.bucketName,
            },
        });

        props.documentBucket.grantReadWrite(createIndexFunction);

        const executionRole = new iam.Role(this, 'CreateIndexMachineExecutionRole', {
            assumedBy: new iam.ServicePrincipal('states.amazonaws.com'),
            inlinePolicies: {
                BedrockInvokePolicy: new iam.PolicyDocument({
                    statements: [
                        new iam.PolicyStatement({
                            effect: iam.Effect.ALLOW,
                            actions: ['bedrock:InvokeModel'],
                            resources: [`arn:aws:bedrock:*::foundation-model/${props.embeddingModelId}`],
                        }),
                    ],
                }),
                LambdaInvokePolicy: new iam.PolicyDocument({
                    statements: [
                        new iam.PolicyStatement({
                            effect: iam.Effect.ALLOW,
                            actions: ['lambda:InvokeFunction'],
                            resources: [
                                chunkingFunction.functionArn,
                                checkTextEmbeddingTaskGroupStatusFunction.functionArn,
                                createIndexFunction.functionArn,
                            ],
                        }),
                    ],
                }),
                S3AccessPolicy: new iam.PolicyDocument({
                    statements: [
                        new iam.PolicyStatement({
                            effect: iam.Effect.ALLOW,
                            actions: ['s3:GetObject', 's3:PutObject'],
                            resources: [props.documentBucket.arnForObjects('*')],
                        }),
                        new iam.PolicyStatement({
                            effect: iam.Effect.ALLOW,
                            actions: ['s3:ListBucket'],
                            resources: [props.documentBucket.bucketArn],
                        }),
                    ],
                }),
                StepFunctionPolicy: new iam.PolicyDocument({
                    statements: [
                        new iam.PolicyStatement({
                            effect: iam.Effect.ALLOW,
                            actions: ['states:StartExecution', 'states:DescribeExecution'],
                            resources: ['*'],
                        }),
                    ],
                }),
                DynamoDBAccessPolicy: new iam.PolicyDocument({
                    statements: [
                        new iam.PolicyStatement({
                            effect: iam.Effect.ALLOW,
                            actions: [
                                'dynamodb:PutItem',
                                'dynamodb:GetItem',
                                'dynamodb:UpdateItem',
                                'dynamodb:Query',
                            ],
                            resources: [props.userContentTable.tableArn],
                        }),
                    ],
                }),
                XRayAccessPolicy: new iam.PolicyDocument({
                    statements: [
                        new iam.PolicyStatement({
                            effect: iam.Effect.ALLOW,
                            actions: [
                                'xray:PutTraceSegments',
                                'xray:PutTelemetryRecords',
                                'xray:GetSamplingRules',
                                'xray:GetSamplingTargets',
                            ],
                            resources: ['*'],
                        }),
                    ],
                }),
            },
        });

        const stateMachineDefinition = stepfunctions.DefinitionBody.fromFile('stepfunctions/CreateIndexMachine.asl.json');


        const CreateIndexMachine = new stepfunctions.StateMachine(this, `${props.appPrefix}-CreateIndexMachine`, {
            definitionBody: stateMachineDefinition,
            role: executionRole,
            definitionSubstitutions: {
                S3Bucket: props.documentBucket.bucketName,
                ChunkingFunctionArn: chunkingFunction.functionArn,
                CheckTextEmbeddingTaskGroupStatusArn: checkTextEmbeddingTaskGroupStatusFunction.functionArn,
                CreateIndexArn: createIndexFunction.functionArn,
                UserContentTable: props.userContentTable.tableName,
            },
        });

        // ---- Lambda: UploadTriggerFunction ----
        const uploadTriggerFunction = new BaseLambda(this, 'UploadTriggerFunction', {
            entry: 'lambda/file_upload/upload_trigger',
            memorySize: 512,
            timeout: cdk.Duration.seconds(30),
            additionalEnvironment: {
                REGION: props.region,
                USER_CONTENT_TABLE: props.userContentTable.tableName,
            },
        })

        props.userContentTable.grantReadWriteData(uploadTriggerFunction);
        uploadTriggerFunction.addEventSource(new eventsources.S3EventSourceV2(props.documentBucket, {
            events: [s3.EventType.OBJECT_CREATED_PUT],
            filters: [{ prefix: 'users_raw_files/' }]
        }));

        const eventPutPolicy = new iam.PolicyStatement({
            actions: ['events:PutEvents'],
            resources: ['*'],
        });
        uploadTriggerFunction.addToRolePolicy(eventPutPolicy);

        const executeEmbeddingFunction = new BaseLambda(this, 'ExecuteCreateIndexMachine', {
            entry: 'lambda/file_upload/execute_create_index_machine',
            memorySize: 512,
            timeout: cdk.Duration.seconds(30),
            additionalEnvironment: {
                REGION: props.region,
                USER_CONTENT_TABLE: props.userContentTable.tableName,
                STATE_MACHINE: CreateIndexMachine.stateMachineArn,
            },
        });
        props.userContentTable.grantWriteData(executeEmbeddingFunction);
        CreateIndexMachine.grantStartExecution(executeEmbeddingFunction);
        executeEmbeddingFunction.addToRolePolicy(new iam.PolicyStatement({
            actions: ['scheduler:DeleteSchedule'],
            resources: [`arn:aws:scheduler:${props.region}:${props.account}:schedule/default/*`],
        }));


        executeEmbeddingFunction.addEventSource(
            new eventsources.DynamoEventSource(props.userContentTable, {
                startingPosition: lambda.StartingPosition.LATEST,
                filters: [
                    {
                        pattern: JSON.stringify({
                            eventName: ['MODIFY'],
                            dynamodb: {
                                NewImage: {
                                    type: {
                                        S: ['folder']
                                    }
                                }
                            }
                        })
                    }
                ]
            })
        )



    }

}
