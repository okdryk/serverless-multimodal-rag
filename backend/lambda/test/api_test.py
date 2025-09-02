import requests
import json

CLIENT_ID = '5ilfplfnjovjv51jf8b97329o'
USERNAME = 'okuda@test'
PASSWORD = 'Pass1234!'
API_URL = 'https://jhu2gn7cq0.execute-api.ap-northeast-1.amazonaws.com/dev/'
REGION = 'ap-northeast-1'


# リクエスト
endpoint = f'https://cognito-idp.{REGION}.amazonaws.com'
headers = {
    'Content-Type': "application/x-amz-json-1.1",
    'X-Amz-Target': "AWSCognitoIdentityProviderService.InitiateAuth",
    'X-Amz-User-Agent': "python-requests"
}
res = requests.post(
    endpoint,
    headers=headers,
    data=json.dumps({
        "AuthFlow": "USER_SRP_AUTH",
        "AuthParameters":
        {"USERNAME": USERNAME,
         "SRP_A": "173ea415aeec2c44c7d550abf53403fba9b368bc18d222f73b14ebf00c3b3ab8c3623435a574a0a7c8c4c0abc45ebc7bf6508c91f64ca75bccd25220e2701130bd0e1cd566b26b0b63c36524976434a9664fe12adeb483a35b34d441c195b263c8a1685aec95d195a9c3b36e0d95543b2853843abf5239e4055c362b4fa1fe47bc2736590ed9167cf2a65a7138eb0ab95a45908ffa3000085b3f7488f9714a822f25a9fecdced074afe6777c4c6c6a00dfa25528fcb9caae830b5d08ac000fd9bafdc505ac097f6f488bd0d91b66b94d0ed44a9c2b494cb24f6771b59bb92b238c60b7248863c7e5c4b4595c6e548d27cef56db7e2d8cc0119df056adf98e3f1c89576cdf9770342e0e85a060bb399637062ac5dd8e59525f4e3838de3b81ad7259e4b5e367e025858726af4c53ef89a1379acdec17d962cd397e0ff0ae34c746e0d3440d16c3e98bed6c7896e6774e43ac2fc39682b0a690f653c0f40c69eff6eb96618317fc6185856e61be64d874cc7cf87ff0e7d3b98f1c099288450c952"
         },
        "ClientId": CLIENT_ID
    })
)
print(res.json())

# {
#     "AuthFlow": "USER_SRP_AUTH",
#     "AuthParameters":
#     {"USERNAME": "USERNAME",
#      "SRP_A": "173ea415aeec2c44c7d550abf53403fba9b368bc18d222f73b14ebf00c3b3ab8c3623435a574a0a7c8c4c0abc45ebc7bf6508c91f64ca75bccd25220e2701130bd0e1cd566b26b0b63c36524976434a9664fe12adeb483a35b34d441c195b263c8a1685aec95d195a9c3b36e0d95543b2853843abf5239e4055c362b4fa1fe47bc2736590ed9167cf2a65a7138eb0ab95a45908ffa3000085b3f7488f9714a822f25a9fecdced074afe6777c4c6c6a00dfa25528fcb9caae830b5d08ac000fd9bafdc505ac097f6f488bd0d91b66b94d0ed44a9c2b494cb24f6771b59bb92b238c60b7248863c7e5c4b4595c6e548d27cef56db7e2d8cc0119df056adf98e3f1c89576cdf9770342e0e85a060bb399637062ac5dd8e59525f4e3838de3b81ad7259e4b5e367e025858726af4c53ef89a1379acdec17d962cd397e0ff0ae34c746e0d3440d16c3e98bed6c7896e6774e43ac2fc39682b0a690f653c0f40c69eff6eb96618317fc6185856e61be64d874cc7cf87ff0e7d3b98f1c099288450c952"
#      },
#     "ClientId": "5ilfplfnjovjv51jf8b97329o"
# }
