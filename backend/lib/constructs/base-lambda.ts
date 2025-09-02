import { Construct } from 'constructs';
import { PythonFunction, PythonFunctionProps } from '@aws-cdk/aws-lambda-python-alpha';
import * as lambda from 'aws-cdk-lib/aws-lambda';

interface BaseLambdaProps extends Omit<PythonFunctionProps, 'entry' | 'runtime' | 'index' | 'handler' | 'architecture' | 'tracing' | 'environment' | 'layers'> {
  entry: string;  // Pythonコードのパス
  index?: string; // デフォルト 'main.py'
  handler?: string; // デフォルト 'lambda_handler'
  additionalEnvironment?: { [key: string]: string };
  addiionalLayers?: lambda.ILayerVersion[];
}

export class BaseLambda extends PythonFunction {
  constructor(scope: Construct, id: string, props: BaseLambdaProps) {
    const appPrefix = scope.node.tryGetContext('appPrefix');

    super(scope, id, {
      ...props,
      functionName: `${appPrefix}-${id}`,
      entry: props.entry,
      index: props.index ?? 'main.py',
      handler: props.handler ?? 'lambda_handler',
      runtime: lambda.Runtime.PYTHON_3_11,
      architecture: lambda.Architecture.X86_64,
      tracing: lambda.Tracing.ACTIVE,
      environment: {
        LOG_LEVEL: 'INFO',
        ...(props.additionalEnvironment ?? {}),
      },
      layers: [
        lambda.LayerVersion.fromLayerVersionArn(
          scope,
          `${id}PowertoolsLayer`,
          `arn:aws:lambda:${process.env.CDK_DEFAULT_REGION}:017000801446:layer:AWSLambdaPowertoolsPythonV3-python311-x86_64:7`
        ),
        ...(props.addiionalLayers ?? [])
      ],
    });

  }
}
