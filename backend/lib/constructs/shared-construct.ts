import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as cognito from 'aws-cdk-lib/aws-cognito';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';
import { CfnOutput } from 'aws-cdk-lib';

export interface SharedConstructProps {
    region: string;
    account: string;
    appPrefix: string;
    repositoryName: string;
}

export class SharedConstruct extends Construct {

    public readonly documentBucket: s3.IBucket;
    public readonly userContentTable: dynamodb.ITable;
    public readonly taskStatusTable: dynamodb.ITable;
    public readonly api: apigateway.RestApi;
    public readonly authorizer: apigateway.CognitoUserPoolsAuthorizer;


    constructor(scope: Construct, id: string, props: SharedConstructProps) {
        super(scope, id);

        const appPrefix = props.appPrefix;
        const bucketName = `${appPrefix}-${props.region}-${props.account}`.toLowerCase();

        this.documentBucket = new s3.Bucket(this, 'DocumentBucket', {
            bucketName: bucketName,
            blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
            removalPolicy: cdk.RemovalPolicy.DESTROY,
            autoDeleteObjects: true,
            cors: [{
                allowedHeaders: ['*'],
                allowedMethods: [
                    s3.HttpMethods.GET,
                    s3.HttpMethods.PUT,
                    s3.HttpMethods.HEAD,
                    s3.HttpMethods.POST,
                    s3.HttpMethods.DELETE,
                ],
                allowedOrigins: ['*'],
            },
            ],
        });

        this.documentBucket.addToResourcePolicy(
            new iam.PolicyStatement({
                sid: 'EnforceHttpsSid',
                effect: iam.Effect.DENY,
                principals: [new iam.AnyPrincipal()],
                actions: ['s3:*'],
                resources: [
                    this.documentBucket.bucketArn,
                    `${this.documentBucket.bucketArn}/*`,
                ],
                conditions: {
                    Bool: {
                        'aws:SecureTransport': 'false',
                    },
                },
            }),
        );

        this.userContentTable = new dynamodb.TableV2(this, 'UserContentTable', {
            tableName: `${appPrefix}-UserContentTable`,
            partitionKey: { name: 'PK', type: dynamodb.AttributeType.STRING },
            sortKey: { name: 'SK', type: dynamodb.AttributeType.STRING },
            billing: dynamodb.Billing.onDemand(),
            removalPolicy: cdk.RemovalPolicy.DESTROY,
            dynamoStream: dynamodb.StreamViewType.NEW_AND_OLD_IMAGES
        });

        this.taskStatusTable = new dynamodb.TableV2(this, 'TaskStatusTable', {
            tableName: `${appPrefix}-TaskStatusTable`,
            partitionKey: { name: 'PK', type: dynamodb.AttributeType.STRING },
            sortKey: { name: 'SK', type: dynamodb.AttributeType.STRING },
            billing: dynamodb.Billing.onDemand(),
            removalPolicy: cdk.RemovalPolicy.DESTROY,
            timeToLiveAttribute: 'ttl',
        });

        const userPool = new cognito.UserPool(this, 'CognitoUserPool', {
            userPoolName: `${appPrefix}-UserPool`,
            autoVerify: { email: true },
            signInAliases: { email: true, },
            passwordPolicy: {
                minLength: 8,
                requireLowercase: true,
                requireUppercase: true,
                requireDigits: true,
                requireSymbols: true,
            },
            selfSignUpEnabled: false,
            removalPolicy: cdk.RemovalPolicy.DESTROY,
        });
        new CfnOutput(this, 'UserPoolId', {
            value: userPool.userPoolId,
            description: 'Cognito User Pool ID',
        });

        const userPoolClient = new cognito.UserPoolClient(this, 'CognitoUserPoolClient', {
            userPool: userPool,
            userPoolClientName: `${appPrefix}-UserPoolClient`,
            generateSecret: false,
        });
        new CfnOutput(this, 'UserPoolClientId', {
            value: userPoolClient.userPoolClientId,
            description: 'Cognito User Pool Client ID',
        });

        this.api = new apigateway.RestApi(this, 'Api', {
            restApiName: 'rag-app-api',
            defaultCorsPreflightOptions: {
                allowOrigins: apigateway.Cors.ALL_ORIGINS,
                allowMethods: apigateway.Cors.ALL_METHODS,
                allowHeaders: ['*'],
            },
            deployOptions: {
                stageName: 'dev',
            },
        });

        this.authorizer = new apigateway.CognitoUserPoolsAuthorizer(this, 'CognitoAuthorizer', {
            cognitoUserPools: [userPool],
        });
    }
}