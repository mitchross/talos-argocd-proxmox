if ($user | type) != "string" or ($user | length) < 3 or ($user | test("[*?]|\\s")) then
  error("Use the direct Omni IAM username, without wildcards")
else
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Deny",
      "Principal": {"AWS": ["*"]},
      "Action": ["s3:*"],
      "Resource": ["arn:aws:s3:::omni-etcd", "arn:aws:s3:::omni-etcd/*"],
      "Condition": {
        "StringNotEquals": {
          "aws:username": [$user],
          "aws:principaltype": ["Account"]
        }
      }
    }
  ]
}
end
