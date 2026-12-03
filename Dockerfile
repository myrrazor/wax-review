FROM python:3.12-slim
RUN groupadd -g 10001 relay && useradd -u 10001 -g relay --create-home relay && install -d -o relay -g relay -m 0700 /data
WORKDIR /app
COPY --chown=relay:relay reviewrelay /app/reviewrelay
ENV REVIEWRELAY_DATA=/data PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
ENTRYPOINT ["python", "-m", "reviewrelay"]
CMD ["serve", "--host", "0.0.0.0"]
