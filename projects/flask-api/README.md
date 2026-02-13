# Flask REST API

A RESTful API built with Flask, featuring user management, JWT authentication, and SQLite database.

## Features

- User CRUD operations
- JWT Authentication
- SQLite database with SQLAlchemy ORM
- Error handling
- Unit tests

## Setup

1. Create a virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Set environment variables (optional):
```bash
export SECRET_KEY="your-secret-key"
export JWT_SECRET_KEY="your-jwt-secret"
export DATABASE_URL="sqlite:///app.db"
```

4. Run the application:
```bash
export FLASK_APP=app
export FLASK_ENV=development
flask run
```

## API Endpoints

- POST /api/users - Create a new user
- GET /api/users - Get all users (requires authentication)
- GET /api/users/{id} - Get a specific user (requires authentication)
- PUT /api/users/{id} - Update a user (requires authentication)
- DELETE /api/users/{id} - Delete a user (requires authentication)
- POST /api/login - Login and get JWT token

## Running Tests

```bash
pytest
```

## API Documentation

### Create User
```
POST /api/users
Content-Type: application/json

{
    "username": "example",
    "email": "example@example.com",
    "password": "password123"
}
```

### Login
```
POST /api/login
Content-Type: application/json

{
    "username": "example",
    "password": "password123"
}
```

### Protected Endpoints
Add the JWT token to the Authorization header:
```
Authorization: Bearer <your-token>
```