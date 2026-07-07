# Emergency Dashboard Application

This project is an Emergency Dashboard application designed to track emergency calls, manage dispatches, and provide real-time updates. It consists of a backend built with FastAPI and a frontend developed using React.

## Project Structure

The project is organized into the following main directories:

- **backend/**: Contains the backend application code.
  - **app/**: The main application code, including API endpoints, models, schemas, and services.
  - **requirements.txt**: Lists the dependencies required for the backend application.
  - **Dockerfile**: Instructions for building a Docker image for the backend.
  - **alembic/**: Contains migration scripts for the database.

- **frontend/**: Contains the frontend application code.
  - **public/**: Static files, including the main HTML file.
  - **src/**: Source code for the React application, including components, pages, and services.
  - **Dockerfile**: Instructions for building a Docker image for the frontend.

- **scripts/**: Contains utility scripts for development and database seeding.

- **tests/**: Contains unit tests for both backend and frontend components.

## Features

- **Real-time Updates**: The application uses WebSocket connections to provide live updates on emergency calls.
- **Call Management**: Users can view current and previous emergency calls, along with dispatch details.
- **Unique Event IDs**: Each emergency call is assigned a unique event ID for tracking purposes.
- **Responsive Design**: The frontend is designed to be user-friendly and responsive.

## Getting Started

To get started with the application, follow these steps:

1. **Clone the Repository**:
   ```
   git clone <repository-url>
   cd emergency-dashboard
   ```

2. **Set Up Environment Variables**:
   Copy the `.env.example` to `.env` and fill in the required environment variables.

3. **Install Backend Dependencies**:
   Navigate to the `backend` directory and install the dependencies:
   ```
   cd backend
   pip install -r requirements.txt
   ```

4. **Run Database Migrations**:
   Ensure your database is set up and run the migrations:
   ```
   alembic upgrade head
   ```

5. **Start the Backend Server**:
   ```
   uvicorn app.main:app --reload
   ```

6. **Install Frontend Dependencies**:
   Navigate to the `frontend` directory and install the dependencies:
   ```
   cd frontend
   npm install
   ```

7. **Start the Frontend Development Server**:
   ```
   npm start
   ```

## Usage

Once both the backend and frontend servers are running, you can access the application in your web browser at `http://localhost:3000`. You will be able to track emergency calls, view dispatches, and manage call details.

## Contributing

Contributions are welcome! Please open an issue or submit a pull request for any enhancements or bug fixes.

## License

This project is licensed under the MIT License. See the LICENSE file for more details.