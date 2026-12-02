# Source validation for the BDCC reconciliation project.
# The data is NOT copied into the image: mount it at /data and collect results from /output.
#
#   docker build -t bdcc-validator .
#   docker run --rm -v "$PWD/BDCC_GROUP_N/development_N:/data:ro" -v "$PWD/validation/output/development_N:/output" bdcc-validator
#
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY validation/validate.py validation/schemas.py ./

ENTRYPOINT ["python", "/app/validate.py"]
CMD ["/data", "--output", "/output"]
