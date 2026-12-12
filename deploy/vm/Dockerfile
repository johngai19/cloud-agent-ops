FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY agent ./agent
COPY ops ./ops
RUN pip install --no-cache-dir .

ENV PORT=8080
EXPOSE 8080
CMD ["python", "-m", "agent.app"]
