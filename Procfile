release: bdnews db migrate --if-configured
web: uvicorn --factory bdnews.asgi:create_app_from_env --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'
