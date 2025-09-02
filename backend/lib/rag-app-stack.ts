import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import { SharedConstruct } from './constructs/shared-construct';
import { UploadAndEmbeddingConstruct } from "./constructs/upload-and-embedding-construct";
import { SearchAndChatConstruct } from "./constructs/search-and-chat-construct";


export class RagAppStack extends cdk.Stack {
    public readonly sharedConstruct: SharedConstruct
    public readonly uploadAndEmbeddingConstruct: UploadAndEmbeddingConstruct
    public readonly searchAndChatConstruct: SearchAndChatConstruct

    constructor(scope: Construct, id: string, props?: cdk.StackProps) {
        super(scope, id, props);

        const region = this.region;
        const account = this.account;
        const appPrefix = scope.node.tryGetContext('appPrefix');
        const repositoryName = scope.node.tryGetContext('repositoryName');
        const embeddingModelId = 'amazon.titan-embed-text-v2:0';
        const generateModelId = 'anthropic.claude-3-haiku-20240307-v1:0';
        const generateCaptionModelId = 'amazon.nova-lite-v1:0';
        const textMaxChunkingSize = "700";

        new cdk.CfnOutput(this, 'Region', {
            value: region,
        });

        this.sharedConstruct = new SharedConstruct(this, 'SharedConstruct', {
            region: region,
            account: account,
            appPrefix: appPrefix,
            repositoryName: repositoryName
        });

        this.uploadAndEmbeddingConstruct = new UploadAndEmbeddingConstruct(this, 'UploadAndEmbeddingConstruct', {
            region: region,
            account: account,
            appPrefix: appPrefix,
            documentBucket: this.sharedConstruct.documentBucket,
            userContentTable: this.sharedConstruct.userContentTable,
            taskStatusTable: this.sharedConstruct.taskStatusTable,
            textMaxChunkingSize: textMaxChunkingSize,
            embeddingModelId: embeddingModelId,
            generateCaptionModelId: generateCaptionModelId,
            api: this.sharedConstruct.api,
            authorizer: this.sharedConstruct.authorizer
        });

        this.searchAndChatConstruct = new SearchAndChatConstruct(this, 'SearchAndChatConstruct', {
            region: region,
            appPrefix: appPrefix,
            documentBucket: this.sharedConstruct.documentBucket,
            userContentTable: this.sharedConstruct.userContentTable,
            taskStatusTable: this.sharedConstruct.taskStatusTable,
            embeddingModelId: embeddingModelId,
            generateModelId: generateModelId,
            api: this.sharedConstruct.api,
            authorizer: this.sharedConstruct.authorizer
        });

    }
}