# Source validation for the BDCC reconciliation project.
# The data is NOT copied into the image: mount a release at /input and collect results from /output.
#
#   docker build -t bdcc-validator .
#   docker run --rm -v "$PWD/BDCC_GROUP_N/development_N:/input:ro" -v "$PWD/BDCC_GROUP_N/validation_output:/output" bdcc-validator
#
# Results land in BDCC_GROUP_N/validation_output/<run>/ (run_record.json, issues.csv).
# For the full release, mount full_N and override the run name:
#   docker run --rm -v "$PWD/BDCC_GROUP_N/full_N:/input:ro" -v "$PWD/BDCC_GROUP_N/validation_output:/output" bdcc-validator \
#     --input /input --output-dir /output --run full
#
FROM python:3.12-slim

WORKDIR /app
COPY validation/validate.py validation/schemas.py ./

ENTRYPOINT ["python", "/app/validate.py"]
CMD ["--input", "/input", "--output-dir", "/output", "--run", "development"]
