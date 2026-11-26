FROM python:3.12-slim
WORKDIR /app
COPY server/ server/
COPY tools/example.py tools/openapi.json tools/manage.py tools/
COPY public/ public/
RUN groupadd --gid 11001 dispatch && useradd --uid 11001 --gid 11001 --no-create-home dispatch && mkdir -p /var/lib/dispatch && chown dispatch:dispatch /var/lib/dispatch
ENV DISPATCH_DATA_DIR=/var/lib/dispatch DISPATCH_HOST=0.0.0.0 DISPATCH_PORT=18876 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
VOLUME ["/var/lib/dispatch"]
EXPOSE 18876
USER dispatch
CMD ["python3","server/main.py"]
