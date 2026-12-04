#!/bin/sh
# Local runtime test only; downloads the public Lambda image if not already cached.
set -eu
if [ "$#" -ne 1 ]; then echo 'Usage: sh deployment/test_linux_package.sh /absolute/package.zip'; exit 2; fi
command -v docker >/dev/null 2>&1 || { echo 'Docker is required; runtime verification has NOT passed.'; exit 1; }
package_path="$1"
test_dir="$(mktemp -d)"
trap 'rm -rf "$test_dir"' EXIT HUP INT TERM
python3 -m zipfile -e "$package_path" "$test_dir"
docker run --rm --platform linux/arm64 --network none --read-only --tmpfs /tmp \
  -v "$test_dir:/var/task:ro" --entrypoint python public.ecr.aws/lambda/python:3.12 \
  -c 'import lambda_function; print(lambda_function.lambda_handler({"action":"healthcheck"},None))'
