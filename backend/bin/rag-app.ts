#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib';
import { RagAppStack } from '../lib/rag-app-stack';

const app = new cdk.App();

const env = { account: process.env.CDK_DEFAULT_ACCOUNT, region: process.env.CDK_DEFAULT_REGION };

new RagAppStack(app, 'RagAppStack', {
  env
});