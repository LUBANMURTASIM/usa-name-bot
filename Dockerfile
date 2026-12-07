FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY bot.py names_us.json Faker-LICENSE.txt ./
CMD ["python", "-u", "bot.py"]
