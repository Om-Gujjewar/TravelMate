
# ✈️ TravelMate – Multi-Agent AI Travel Planner

**Your Personal AI Travel Companion**

TravelMate is an AI-powered travel planning application that uses multiple specialized AI agents to generate personalized travel itineraries based on a user's destination, budget, travel dates, interests, and transportation preferences.

Built using **Python, FastAPI, React, LangChain, and LangGraph**, TravelMate simplifies travel planning by combining destination research, weather analysis, budget planning, and itinerary generation into one intelligent application.

---

## 🌟 Features

- **AI-Powered Destination Research:** Discover popular attractions and places to visit at your destination.
- **Multi-Agent Architecture:** Uses specialized AI agents to handle different travel-planning tasks.
- **Smart Budget Planning:** Generates estimated travel expenses based on the user's budget.
- **Weather-Based Recommendations:** Uses weather information to help identify suitable days for visiting attractions.
- **Day-Wise Itinerary:** Creates a structured travel plan with daily activities and estimated costs.
- **Transportation Planning:** Supports travel preferences such as flights, trains, buses, and cars.
- **Personalized Recommendations:** Considers interests such as nature, beaches, mountains, adventure, food, and nightlife.
- **Itinerary Modification:** Allows users to request changes to their generated travel plans.
- **Budget Validation:** Checks estimated expenses against the user's available budget.
- **Interactive User Interface:** Provides a clean and responsive interface for planning trips.

---

## 🧠 Multi-Agent Architecture

TravelMate uses a multi-agent workflow powered by LangGraph.

Each specialized agent is responsible for a particular task.

| Agent / Component | Responsibility |
|---|---|
| Research Agent | Finds destinations, attractions, and relevant travel information. |
| Weather Component | Retrieves weather information and supports weather-based recommendations. |
| Budget Agent | Estimates transportation, accommodation, food, and activity expenses. |
| Itinerary Agent | Generates a structured day-wise travel itinerary. |
| Validation Agent | Checks the generated plan and validates budget constraints. |

### Workflow

1. User enters travel details.
2. Research Agent identifies suitable attractions and destinations.
3. Weather Component retrieves relevant weather information.
4. Budget Agent calculates estimated travel expenses.
5. Itinerary Agent generates a personalized day-wise plan.
6. Validation Agent checks the itinerary and budget.
7. The final travel plan is displayed to the user.
8. Users can request modifications to update their itinerary.

### Architecture Diagram

```mermaid
flowchart TD
    A[User Input] --> B[FastAPI Backend]
    B --> C[LangGraph Workflow]

    C --> D[Research Agent]
    C --> E[Weather Component]
    C --> F[Budget Agent]

    D --> G[Itinerary Agent]
    E --> G
    F --> G

    G --> H[Validation Agent]
    H --> I{Plan Valid?}

    I -->|Yes| J[Final Travel Itinerary]
    I -->|No| K[Refine Travel Plan]
    K --> C

    J --> L[React Frontend]
    L --> M[User]
```

---

## 🛠️ Tech Stack

### Frontend
- React.js
- JavaScript
- HTML5
- CSS3
- Vite

### Backend
- Python
- FastAPI
- Uvicorn
- Pydantic

### AI & Agent Framework
- LangChain
- LangGraph
- Groq API
- Large Language Models (LLMs)

### APIs & Tools
- Weather API
- HTTPX
- External travel research tools, where configured

### Deployment
- GitHub – Version Control
- Render – Backend Deployment
- Netlify – Frontend Deployment

---

## 📂 Project Structure

```text
TravelMate/
│
├── backend/
│   ├── main.py
│   ├── requirements.txt
│   ├── .env.example
│   │
│   ├── agents/
│   ├── tools/
│   ├── services/
│   └── ...
│
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── components/
│   │   ├── assets/
│   │   ├── App.jsx
│   │   └── ...
│   │
│   ├── package.json
│   └── ...
│
├── .gitignore
└── README.md
```

*Note: The structure above is illustrative. Adjust folder and file names to match your actual project.*

---

## ⚙️ Installation and Setup

Follow these steps to run TravelMate locally.

### 1. Clone the Repository

```bash
git clone https://github.com/YOUR_USERNAME/TravelMate.git
```

Navigate to the project directory:

```bash
cd TravelMate
```

### 2. Backend Setup

Navigate to the backend folder:

```bash
cd backend
```

Create a virtual environment:

```bash
python -m venv venv
```

Activate the virtual environment.

**Windows:**

```bash
venv\Scripts\activate
```

**Linux / macOS:**

```bash
source venv/bin/activate
```

Install the required dependencies:

```bash
pip install -r requirements.txt
```

### 3. Configure Environment Variables

Create a `.env` file inside the `backend` directory.

```env
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=your_configured_model
```

Replace the placeholder with your actual API key and use the model name configured by your application.

**Important:** Never upload your `.env` file or API keys to GitHub.

### 4. Start the Backend Server

From the `backend` directory, run:

```bash
uvicorn main:app --reload
```

The backend will be available at:

```text
http://127.0.0.1:8000
```

FastAPI interactive API documentation:

```text
http://127.0.0.1:8000/docs
```

### 5. Frontend Setup

Open another terminal and navigate to the frontend directory:

```bash
cd frontend
```

Install frontend dependencies:

```bash
npm install
```

Create a `.env` file inside the `frontend` directory:

```env
VITE_API_BASE_URL=http://127.0.0.1:8000
```

Start the frontend development server:

```bash
npm run dev
```

Open the local URL displayed in your terminal, usually:

```text
http://localhost:5173
```

---

## 🔑 Environment Variables

| Variable | Description |
|---|---|
| `GROQ_API_KEY` | API key for accessing Groq models. |
| `GROQ_MODEL` | Model identifier used by the backend, if configured. |
| `VITE_API_BASE_URL` | Backend API base URL used by the frontend. |

Keep all secret keys in environment variables. Do not commit real credentials to the repository.

---

## 🚀 Deployment

TravelMate can be deployed using GitHub, Render, and Netlify.

### Backend Deployment – Render

1. Push your project to GitHub.
2. Open [Render](https://render.com/).
3. Create a new **Web Service**.
4. Connect your GitHub repository.
5. Configure the backend service:

| Setting | Value |
|---|---|
| Root Directory | `backend` |
| Runtime | Python |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn main:app --host 0.0.0.0 --port $PORT` |

6. Add your environment variables in Render:

```env
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=your_configured_model
```

7. Deploy the service.

Your backend URL will look like:

```text
https://your-backend-name.onrender.com
```

### Frontend Deployment – Netlify

1. Open [Netlify](https://www.netlify.com/).
2. Select **Add new project** and import your GitHub repository.
3. Configure the frontend:

| Setting | Value |
|---|---|
| Base Directory | `frontend` |
| Build Command | `npm run build` |
| Publish Directory | `dist` |

4. Add the frontend environment variable:

```env
VITE_API_BASE_URL=https://your-backend-name.onrender.com
```

5. Deploy the frontend.

**Important:** Configure FastAPI CORS to allow requests from your deployed Netlify domain. Rebuild and redeploy the frontend after changing its environment variables.

---

## 🎯 Example Travel Planning Input

A user can provide travel details such as:

| Parameter | Example |
|---|---|
| Starting Location | Nagpur |
| Destination | Goa |
| Travel Budget | ₹30,000 |
| Number of Travelers | 2 |
| Travel Dates | Selected travel dates |
| Transportation | Bus |
| Interests | Beaches, Nature, Food |
| Travel Preference | Balanced |

TravelMate uses these details to generate a personalized travel plan with estimated expenses and daily activities.

---

## 🔮 Future Enhancements

- Real-time hotel and flight booking integration.
- Live train and bus availability.
- Interactive maps and route optimization.
- More advanced long-term travel memory.
- Multi-destination trip planning.
- Personalized recommendations based on previous trips.
- More detailed expense tracking.
- Improved real-time travel information.

---

## 💡 Key Highlights

- Multi-agent AI application using LangGraph.
- Specialized agents for travel research, budgeting, and itinerary generation.
- LLM-powered reasoning and recommendations.
- Weather-aware travel planning.
- Budget validation and itinerary refinement.
- Full-stack application using React and FastAPI.
- Separate frontend and backend deployment.

---

## 👨‍💻 Author

**Om Gujjewar**

B.Tech – Computer Science and Engineering  
Specialization: Artificial Intelligence and Machine Learning

**Interests:** AI Engineering | Generative AI | LLMs | LangChain | LangGraph | Multi-Agent Systems

- GitHub: https://github.com/YOUR_USERNAME
- LinkedIn: https://www.linkedin.com/in/YOUR_PROFILE/

---

## ⭐ Support

If you find this project interesting, consider giving the repository a ⭐ on GitHub!

---

**TravelMate – Plan Smarter. Travel Better. Explore More.** ✈️
