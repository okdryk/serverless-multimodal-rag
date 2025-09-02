import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import { BaseLambda } from './base-lambda';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as stepfunctions from 'aws-cdk-lib/aws-stepfunctions';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import * as lambdaEventSources from 'aws-cdk-lib/aws-lambda-event-sources';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';

export interface SearchAndChatConstructProps {
    region: string;
    appPrefix: string;
    documentBucket: s3.IBucket;
    userContentTable: dynamodb.ITable;
    taskStatusTable: dynamodb.ITable;
    embeddingModelId: string;
    generateModelId: string;
    api: apigateway.RestApi
    authorizer: apigateway.CognitoUserPoolsAuthorizer;
}


export class SearchAndChatConstruct extends Construct {
    private readonly documentBucket: s3.IBucket;
    private readonly userContentTable: dynamodb.ITable;
    private readonly embeddingModelId: string;
    private readonly generateModelId: string;
    private readonly taskStatusTable: dynamodb.ITable;
    private readonly SearchMachine: stepfunctions.StateMachine;
    private readonly api: apigateway.RestApi;
    private readonly authorizer: apigateway.CognitoUserPoolsAuthorizer;

    constructor(scope: Construct, id: string, props: SearchAndChatConstructProps) {
        super(scope, id);

        this.documentBucket = props.documentBucket;
        this.userContentTable = props.userContentTable;
        this.taskStatusTable = props.taskStatusTable;
        this.embeddingModelId = props.embeddingModelId;
        this.generateModelId = props.generateModelId;
        this.api = props.api;
        this.authorizer = props.authorizer;

        const searchIndexDLQ = new sqs.Queue(this, 'searchIndexDLQ', {
            queueName: `${props.appPrefix}-searchIndexDLQ`,
            retentionPeriod: cdk.Duration.seconds(86400),
            visibilityTimeout: cdk.Duration.seconds(180),
            receiveMessageWaitTime: cdk.Duration.seconds(20),
        });

        const searchIndexQueue = new sqs.Queue(this, 'searchIndexQueue', {
            queueName: `${props.appPrefix}-searchIndexQueue`,
            visibilityTimeout: cdk.Duration.seconds(900),
            retentionPeriod: cdk.Duration.seconds(3600),
            receiveMessageWaitTime: cdk.Duration.seconds(20),
            deadLetterQueue: {
                maxReceiveCount: 3,
                queue: searchIndexDLQ,
            },
        });

        // HTTPS-only policy
        searchIndexQueue.addToResourcePolicy(
            new iam.PolicyStatement({
                sid: 'AllowSecureTransportOnly',
                effect: iam.Effect.DENY,
                principals: [new iam.AnyPrincipal()],
                actions: ['sqs:*'],
                resources: [searchIndexQueue.queueArn],
                conditions: {
                    Bool: {
                        'aws:SecureTransport': 'false',
                    },
                },
            }),
        );

        const sendSearchJobToSQSFunction = new BaseLambda(this, 'SendSearchJobToSQSFunction', {
            entry: 'lambda/search/send_search_job_to_sqs',
            timeout: cdk.Duration.seconds(900),
            memorySize: 256,
            additionalEnvironment: {
                BUCKET: this.documentBucket.bucketName,
                QUEUE: searchIndexQueue.queueUrl,
            },
        });

        this.documentBucket.grantRead(sendSearchJobToSQSFunction);
        searchIndexQueue.grantSendMessages(sendSearchJobToSQSFunction);

        const searchIndexFunction = new BaseLambda(this, 'SearchIndexFunction', {
            entry: 'lambda/search/search_index',
            timeout: cdk.Duration.seconds(900),
            memorySize: 1024,
            ephemeralStorageSize: cdk.Size.mebibytes(5124),
            additionalEnvironment: {
                REGION: props.region,
                BUCKET: this.documentBucket.bucketName,
                TASK_STATUS_TABLE: this.taskStatusTable.tableName,
                TTL_SECONDS: "21600",
            },
        });

        this.documentBucket.grantRead(searchIndexFunction);
        this.taskStatusTable.grantWriteData(searchIndexFunction);

        searchIndexFunction.addEventSource(new lambdaEventSources.SqsEventSource(searchIndexQueue, {
            batchSize: 3,
        }));


        const checkSearchIndexTaskGroupStatusFunction = new BaseLambda(this, 'CheckSearchIndexTaskGroupStatusFunction', {
            entry: 'lambda/search/check_search_index_task_group_status',
            timeout: cdk.Duration.seconds(10),
            memorySize: 128,
            ephemeralStorageSize: cdk.Size.mebibytes(512),
            additionalEnvironment: {
                TASK_STATUS_TABLE: this.taskStatusTable.tableName,
            },
        });

        this.taskStatusTable.grantReadData(checkSearchIndexTaskGroupStatusFunction);

        const rerankChunkFunction = new BaseLambda(this, 'RerankChunkFunction', {
            entry: 'lambda/search/rerank_chunks',
            timeout: cdk.Duration.seconds(900),
            memorySize: 512,
            ephemeralStorageSize: cdk.Size.mebibytes(5124),
            additionalEnvironment: {
                BUCKET: this.documentBucket.bucketName,
                TASK_STATUS_TABLE: this.taskStatusTable.tableName,
            },
        });

        this.documentBucket.grantRead(rerankChunkFunction);
        this.taskStatusTable.grantReadData(rerankChunkFunction);

        const generateResponseFunction = new BaseLambda(this, 'GenerateResponseFunction', {
            entry: 'lambda/chat/generate_response',
            timeout: cdk.Duration.seconds(60),
            memorySize: 512,
            ephemeralStorageSize: cdk.Size.mebibytes(5120),
            additionalEnvironment: {
                REGION: props.region,
                MODEL_ID: this.generateModelId,
                USER_CONTENT_TABLE: this.userContentTable.tableName,
                TASK_STATUS_TABLE: this.taskStatusTable.tableName,
                BUCKET: this.documentBucket.bucketName,
                POWERTOOLS_METRICS_NAMESPACE: `${props.appPrefix}/GnerateResponseProcessing`,
                POWERTOOLS_SERVICE_NAME: `${props.appPrefix}-generate-response-service`,
            },
        });

        this.documentBucket.grantRead(generateResponseFunction);
        this.userContentTable.grantReadWriteData(generateResponseFunction);
        this.taskStatusTable.grantReadWriteData(generateResponseFunction);

        generateResponseFunction.addToRolePolicy(new iam.PolicyStatement({
            effect: iam.Effect.ALLOW,
            actions: ['bedrock:InvokeModel'],
            resources: [`arn:aws:bedrock:*::foundation-model/${this.generateModelId}`],
        }));

        const executionRole = new iam.Role(this, 'CreateIndexMachineExecutionRole', {
            assumedBy: new iam.ServicePrincipal('states.amazonaws.com'),
            inlinePolicies: {
                LambdaInvokePolicy: new iam.PolicyDocument({
                    statements: [
                        new iam.PolicyStatement({
                            effect: iam.Effect.ALLOW,
                            actions: ['lambda:InvokeFunction'],
                            resources: [
                                searchIndexFunction.functionArn,
                                rerankChunkFunction.functionArn,
                                generateResponseFunction.functionArn,
                                checkSearchIndexTaskGroupStatusFunction.functionArn,
                                sendSearchJobToSQSFunction.functionArn,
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
                            actions: ['states:StartExecution', 'states:DescribeExecution', 'states:RedriveExecution'],
                            resources: ['*'],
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

        const stateMachineDefinition = stepfunctions.DefinitionBody.fromFile('stepfunctions/SearchMachine.asl.json');

        this.SearchMachine = new stepfunctions.StateMachine(this, `${props.appPrefix}-SearchMachine`, {
            definitionBody: stateMachineDefinition,
            role: executionRole,
            definitionSubstitutions: {
                S3Bucket: this.documentBucket.bucketName,
                SendSearchJobToSQSArn: sendSearchJobToSQSFunction.functionArn,
                CheckSearchIndexTaskGroupStatusArn: checkSearchIndexTaskGroupStatusFunction.functionArn,
                RerankChunkArn: rerankChunkFunction.functionArn,
                GenerateResponseArn: generateResponseFunction.functionArn,
            }
        })


        const getAllFoldersFunction = new BaseLambda(this, 'GetAllFoldersFunction', {
            entry: 'lambda/chat/get_all_folders',
            additionalEnvironment: {
                REGION: props.region,
                USER_CONTENT_TABLE: this.userContentTable.tableName,
            },
        })
        this.userContentTable.grantReadData(getAllFoldersFunction)

        const folders = this.api.root.addResource('folders');
        folders.addMethod('GET', new apigateway.LambdaIntegration(getAllFoldersFunction), {
            authorizer: this.authorizer,
            authorizationType: apigateway.AuthorizationType.COGNITO
        });

        const addChatFunction = new BaseLambda(this, 'AddChatFunction', {
            entry: 'lambda/chat/add_chat',
            additionalEnvironment: {
                REGION: props.region,
                USER_CONTENT_TABLE: this.userContentTable.tableName,
            },
        })
        this.userContentTable.grantReadWriteData(addChatFunction);
        const folderId = folders.addResource('{folderId}');
        folderId.addMethod('POST', new apigateway.LambdaIntegration(addChatFunction), {
            authorizer: this.authorizer,
            authorizationType: apigateway.AuthorizationType.COGNITO
        });

        const deleteFolderFunction = new BaseLambda(this, 'DeleteFolderFunction', {
            entry: 'lambda/chat/delete_folder',
            additionalEnvironment: {
                REGION: props.region,
                USER_CONTENT_TABLE: this.userContentTable.tableName,
                BUCKET: this.documentBucket.bucketName,
            },
        })
        this.userContentTable.grantReadWriteData(deleteFolderFunction);
        this.documentBucket.grantReadWrite(deleteFolderFunction);
        folderId.addMethod('DELETE', new apigateway.LambdaIntegration(deleteFolderFunction), {
            authorizer: this.authorizer,
            authorizationType: apigateway.AuthorizationType.COGNITO
        })


        const getChatWithFolderInfoFunction = new BaseLambda(this, 'getChatWithFolderInfoFunction', {
            entry: 'lambda/chat/get_chat_with_folder_info',
            additionalEnvironment: {
                REGION: props.region,
                USER_CONTENT_TABLE: this.userContentTable.tableName,
            },
        })
        this.userContentTable.grantReadData(getChatWithFolderInfoFunction);
        const chatId = folderId.addResource('{chatId}');
        chatId.addMethod('GET', new apigateway.LambdaIntegration(getChatWithFolderInfoFunction), {
            authorizer: this.authorizer,
            authorizationType: apigateway.AuthorizationType.COGNITO
        })


        const queryEmbeddingFunction = new BaseLambda(this, 'QueryEmbeddingFunction', {
            entry: 'lambda/chat/query_embedding',
            memorySize: 1024,
            timeout: cdk.Duration.seconds(60),
            ephemeralStorageSize: cdk.Size.mebibytes(5124),
            additionalEnvironment: {
                MODEL_ID: this.embeddingModelId,
                REGION: props.region,
                STATE_MACHINE: this.SearchMachine.stateMachineArn,
                TASK_STATUS_TABLE: this.taskStatusTable.tableName,
                USER_CONTENT_TABLE: this.userContentTable.tableName,
            },
        })
        this.documentBucket.grantRead(queryEmbeddingFunction);
        this.taskStatusTable.grantReadWriteData(queryEmbeddingFunction);
        this.userContentTable.grantReadWriteData(queryEmbeddingFunction);
        this.SearchMachine.grantStartExecution(queryEmbeddingFunction);
        queryEmbeddingFunction.addToRolePolicy(new iam.PolicyStatement({
            actions: ['bedrock:InvokeModel'],
            resources: [`arn:aws:bedrock:*::foundation-model/${this.embeddingModelId}`],
            effect: iam.Effect.ALLOW,
        }));
        const search = this.api.root.addResource('search');
        const searchFolderId = search.addResource('{folderId}');
        const searchChatId = searchFolderId.addResource('{chatId}');
        searchChatId.addMethod('POST', new apigateway.LambdaIntegration(queryEmbeddingFunction), {
            authorizer: this.authorizer,
            authorizationType: apigateway.AuthorizationType.COGNITO
        });

        const pollingRequestStatusFunction = new BaseLambda(this, 'PollingRequestStatusFunction', {
            entry: 'lambda/chat/polling_request_status',
            memorySize: 1024,
            timeout: cdk.Duration.seconds(60),
            additionalEnvironment: {
                TASK_STATUS_TABLE: this.taskStatusTable.tableName,
            },
        })

        this.taskStatusTable.grantReadData(pollingRequestStatusFunction)
        const pollingRequestStatus = this.api.root.addResource('polling_request_status');
        const requestId = pollingRequestStatus.addResource('{requestId}');
        requestId.addMethod('GET', new apigateway.LambdaIntegration(pollingRequestStatusFunction), {
            authorizer: this.authorizer,
            authorizationType: apigateway.AuthorizationType.COGNITO
        });

    }
}