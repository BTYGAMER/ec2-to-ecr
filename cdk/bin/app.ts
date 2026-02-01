#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib';
import { ScoringFanoutStack } from '../lib/scoring-stack';

const app = new cdk.App();

new ScoringFanoutStack(app, 'ScoringFanoutStack', {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION,
  },
});
