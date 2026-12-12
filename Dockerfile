FROM python:3.12-slim
RUN groupadd -g 10001 relay && useradd -u 10001 -g relay --create-home relay && install -d -o relay -g relay -m 0700 /data
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY wax_review ./wax_review
RUN --mount=type=secret,id=pip_ca \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi && \
    python -m pip install --no-cache-dir .
WORKDIR /home/relay
ENV WAX_REVIEW_DATA=/data PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
ENTRYPOINT ["wax-review"]
CMD ["serve", "--host", "0.0.0.0"]
