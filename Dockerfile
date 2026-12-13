FROM python:3.12-slim AS source
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN useradd --system --create-home --user-group runledger
COPY pyproject.toml ./
COPY src ./src

FROM source AS runtime
RUN pip install --no-cache-dir .
USER runledger
ENTRYPOINT ["runledger"]
CMD ["worker", "--watch"]

FROM source AS dashboard
RUN pip install --no-cache-dir ".[web]"
USER runledger
ENTRYPOINT ["python", "-m", "runledger.web"]

FROM source AS test
RUN pip install --no-cache-dir ".[test]"
COPY tests ./tests
USER runledger
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider"]
