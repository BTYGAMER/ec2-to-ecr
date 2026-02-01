FROM public.ecr.aws/docker/library/python:3.11-slim

WORKDIR /app
COPY scorer /app/scorer

RUN pip install --no-cache-dir -r /app/scorer/requirements.txt

# This image is invoked by ECS with command overrides from SSM scorer config.
CMD ["python", "-m", "scorer.main"]
