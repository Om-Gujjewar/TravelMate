
import os
import json
import math
import re
from pathlib import Path
from datetime import datetime, timedelta
from typing import TypedDict, Any
from urllib.parse import urlparse, urlencode
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
import time
import logging

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request as FastAPIRequest
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, END
from tavily import TavilyClient


# ============================================================
# 1. ENVIRONMENT
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

APP_VERSION = "11.0.0"

# Centralized application logging. Keep detailed exceptions in the backend
# terminal/logs; never send stack traces or secrets to the frontend.
logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)
logger = logging.getLogger("travel_mate")


# ============================================================
# 2. FASTAPI
# ============================================================

app = FastAPI(
    title="Advanced Multi-Agent Travel Planner",
    description=(
        "AI travel planner with geographic sightseeing plans, detailed budget allocations and deterministic transport estimates, "
        "Tavily research, budget management and realistic itineraries."
    ),
    version=APP_VERSION
)

# Allow local development origins plus the deployed frontend domain.
# Set FRONTEND_URL in Render to your exact Netlify URL, for example:
# FRONTEND_URL=https://your-site-name.netlify.app
# Multiple production/preview origins can optionally be comma-separated
# in FRONTEND_URLS.
allowed_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

frontend_url = os.getenv("FRONTEND_URL", "").strip().rstrip("/")
if frontend_url:
    allowed_origins.append(frontend_url)

frontend_urls = os.getenv("FRONTEND_URLS", "")
for origin in frontend_urls.split(","):
    origin = origin.strip().rstrip("/")
    if origin and origin not in allowed_origins:
        allowed_origins.append(origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# 2A. CENTRALIZED API ERROR HANDLERS
# ============================================================

@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(
    request: FastAPIRequest,
    exc: RequestValidationError
):
    """Return readable validation errors without exposing submitted values."""
    errors = []
    for item in exc.errors():
        location = [str(part) for part in item.get("loc", []) if part != "body"]
        field = ".".join(location) or "request"
        errors.append({
            "field": field,
            "message": item.get("msg", "Invalid value.")
        })

    logger.warning(
        "Request validation failed: %s %s | %s",
        request.method, request.url.path, errors
    )
    return JSONResponse(
        status_code=422,
        content={
            "success": False,
            "detail": "Please check your trip details and correct the highlighted fields.",
            "error_code": "VALIDATION_ERROR",
            "errors": errors
        }
    )


@app.exception_handler(Exception)
async def unexpected_exception_handler(request: FastAPIRequest, exc: Exception):
    """Catch otherwise-unhandled errors and return a safe API response."""
    logger.exception(
        "Unhandled API error on %s %s",
        request.method, request.url.path
    )
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "detail": "An unexpected server error occurred. Please try again. If the problem continues, check the backend logs.",
            "error_code": "INTERNAL_SERVER_ERROR"
        }
    )


# ============================================================
# 3. REQUEST MODELS
# ============================================================

class TransportOptionsRequest(BaseModel):
    origin: str = Field(min_length=2, max_length=100)
    destination: str = Field(min_length=2, max_length=100)
    travelers: int = Field(gt=0, le=50)
    startDate: str
    budget: float | None = Field(default=None, gt=0, le=100000000)

    @field_validator("origin", "destination")
    @classmethod
    def clean_city_names(cls, value):
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Please enter a valid city name.")
        return value

    @field_validator("startDate")
    @classmethod
    def validate_date(cls, value):
        try:
            parsed = datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except (ValueError, TypeError):
            raise ValueError("Date must use YYYY-MM-DD format.")
        if parsed < datetime.now().date():
            raise ValueError("Travel date cannot be in the past.")
        return parsed.isoformat()


class TripRequest(BaseModel):
    origin: str = Field(min_length=2, max_length=100)
    destination: str = Field(min_length=2, max_length=100)
    budget: float = Field(gt=0, le=100000000)
    days: int = Field(gt=0, le=30)
    startDate: str
    travelers: int = Field(gt=0, le=50)
    interests: list[str] = Field(default_factory=list)
    transportMode: str
    transportCost: float = Field(ge=0, le=10000000)
    oneWayTravelHours: float = Field(gt=0, le=200)

    @field_validator("origin", "destination")
    @classmethod
    def clean_city_names(cls, value):
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Please enter a valid city name.")
        return value

    @field_validator("startDate")
    @classmethod
    def validate_date(cls, value):
        try:
            parsed = datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except (ValueError, TypeError):
            raise ValueError("Date must use YYYY-MM-DD format.")
        if parsed < datetime.now().date():
            raise ValueError("Travel date cannot be in the past.")
        return parsed.isoformat()

    @field_validator("transportMode")
    @classmethod
    def validate_transport_mode(cls, value):
        value = value.strip().title()
        if value not in {"Train", "Bus", "Flight", "Car"}:
            raise ValueError("Choose Train, Bus, Flight or Car.")
        return value

    @field_validator("interests")
    @classmethod
    def clean_interests(cls, values):
        return [
            str(item).strip()
            for item in values
            if str(item).strip()
        ][:15]


# ============================================================
# 4. LANGGRAPH STATE
# ============================================================

class TravelState(TypedDict, total=False):
    trip: dict[str, Any]
    destinations: str
    budget_plan: str
    budget_data: dict[str, Any]
    weather_report: str
    itinerary: str
    travel_constraints: dict[str, Any]
    day_schedule: list[dict[str, Any]]
    web_research: dict[str, Any]
    web_research_text: str
    agent_errors: list[str]


# ============================================================
# 5. GENERAL HELPERS
# ============================================================

def safe_number(value, default=0.0):
    try:
        number = float(value)
        if not math.isfinite(number):
            return default
        return max(0.0, number)
    except (TypeError, ValueError):
        return default


def format_inr(amount):
    return f"₹{float(amount):,.0f}"


def get_groq_model(max_completion_tokens=700):
    """Create the Groq chat model after validating the configured API key."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()

    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is missing or empty. Add it to backend/.env and restart the backend."
        )

    return ChatGroq(
        model="openai/gpt-oss-120b",
        api_key=api_key,
        temperature=0.2,
        max_retries=2,
        timeout=90,
        max_completion_tokens=max_completion_tokens,
        reasoning_effort="low"
    )


def ask_groq(model, prompt):
    """Invoke Groq and normalize its response into non-empty plain text."""
    response = model.invoke(prompt)
    content = getattr(response, "content", None)

    if isinstance(content, str):
        result = content.strip()
    elif isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                text_value = item.get("text")
                if text_value:
                    parts.append(str(text_value))
            elif item is not None:
                parts.append(str(item))
        result = "\\n".join(parts).strip()
    elif content is None:
        result = ""
    else:
        result = str(content).strip()

    if not result:
        raise RuntimeError("Groq returned an empty response.")
    return result


def extract_json(text):
    cleaned = text.strip()

    cleaned = re.sub(
        r"^```(?:json)?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE
    )

    cleaned = re.sub(r"\s*```$", "", cleaned)

    start = cleaned.find("{")
    end = cleaned.rfind("}")

    if start == -1 or end == -1:
        raise ValueError("AI did not return valid JSON.")

    return json.loads(cleaned[start:end + 1])


# ============================================================
# 6. TAVILY WEB SEARCH
# ============================================================

def get_tavily_client():
    api_key = os.getenv("TAVILY_API_KEY", "").strip()

    if not api_key:
        return None

    return TavilyClient(api_key=api_key)


def clean_search_results(response, category, limit=3):
    cleaned = []

    for item in (response or {}).get("results", [])[:limit]:
        url = str(item.get("url", "")).strip()
        title = str(item.get("title", "")).strip()
        content = str(item.get("content", "")).strip()

        parsed = urlparse(url)

        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue

        cleaned.append({
            "category": category,
            "title": title[:250] or parsed.netloc,
            "url": url,
            "domain": parsed.netloc,
            "snippet": content[:900],
            "relevance_score": safe_number(item.get("score"))
        })

    return cleaned


def tavily_search(query, category, max_results=3):
    client = get_tavily_client()

    if client is None:
        return {
            "success": False,
            "category": category,
            "query": query,
            "results": [],
            "error": "TAVILY_API_KEY is not configured."
        }

    try:
        response = client.search(
            query=query,
            search_depth="basic",
            topic="general",
            max_results=max_results,
            include_answer=False,
            include_raw_content=False,
            country="india"
        )

        results = clean_search_results(
            response,
            category,
            limit=max_results
        )

        return {
            "success": True,
            "category": category,
            "query": query,
            "results": results,
            "error": None
        }

    except Exception as error:
        logger.exception("Tavily search failed for category '%s'", category)
        return {
            "success": False,
            "category": category,
            "query": query,
            "results": [],
            "error": "Web search is temporarily unavailable. Check the backend logs for details."
        }


def build_trip_web_research(trip):
    origin = trip["origin"]
    destination = trip["destination"]
    start_date = trip["startDate"]
    days = trip["days"]

    interests = (
        ", ".join(trip.get("interests", []))
        or "popular attractions"
    )

    searches = [
        tavily_search(
            f"Official tourism attractions and visitor information "
            f"in {destination}, India; {interests}",
            "destination",
            3
        ),
        tavily_search(
            f"Budget accommodation in {destination}, India "
            f"for travel starting {start_date}, {days} days",
            "accommodation",
            3
        ),
        tavily_search(
            f"Transport information from {origin} to {destination}, "
            f"India for {start_date}",
            "transport",
            3
        )
    ]

    all_sources = []

    for search in searches:
        all_sources.extend(search["results"])

    unique_sources = []
    seen_urls = set()

    for source in all_sources:
        if source["url"] not in seen_urls:
            seen_urls.add(source["url"])
            unique_sources.append(source)

    successful = sum(
        1 for item in searches if item["success"]
    )

    return {
        "enabled": bool(
            os.getenv("TAVILY_API_KEY", "").strip()
        ),
        "status": (
            "success" if successful == len(searches)
            else "partial" if successful > 0
            else "unavailable"
        ),
        "searched_at": datetime.now().astimezone().isoformat(),
        "searches": [
            {
                "category": item["category"],
                "query": item["query"],
                "success": item["success"],
                "result_count": len(item["results"]),
                "error": item["error"]
            }
            for item in searches
        ],
        "sources": unique_sources,
        "notice": (
            "Web search results are reference information only. "
            "They do not confirm ticket or hotel availability."
        )
    }


def format_web_research_for_agents(research):
    lines = []

    for source in research.get("sources", []):
        lines.append(
            f"- Category: {source['category']}\n"
            f"  Title: {source['title']}\n"
            f"  Website: {source['domain']}\n"
            f"  URL: {source['url']}\n"
            f"  Snippet: {source['snippet']}"
        )

    if not lines:
        return "No web search results were available."

    return "\n\n".join(lines)[:6500]


# ============================================================
# 7. CITY LOOKUP AND ROUTE DISTANCE DATA
# ============================================================

# Coordinates for frequently used Indian cities. Other Indian cities are
# looked up on demand through Nominatim and cached locally.
CITY_COORDINATES = {
    "nagpur": (21.1458, 79.0882),
    "goa": (15.2993, 74.1240),
    "panaji": (15.4909, 73.8278),
    "margao": (15.2832, 73.9862),
    "madgaon": (15.2832, 73.9862),
    "mumbai": (19.0760, 72.8777),
    "pune": (18.5204, 73.8567),
    "delhi": (28.6139, 77.2090),
    "new delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "bangalore": (12.9716, 77.5946),
    "bengaluru": (12.9716, 77.5946),
    "chennai": (13.0827, 80.2707),
    "kolkata": (22.5726, 88.3639),
    "ahmedabad": (23.0225, 72.5714),
    "jaipur": (26.9124, 75.7873),
    "indore": (22.7196, 75.8577),
    "ujjain": (23.1765, 75.7885),
    "bhopal": (23.2599, 77.4126),
    "nashik": (19.9975, 73.7898),
    "aurangabad": (19.8762, 75.3433),
    "chhatrapati sambhajinagar": (19.8762, 75.3433),
}

# Airport coordinates are planning references, not live airport or flight data.
# Ujjain has no mapped commercial airport here, so the nearest major airport
# is represented as Indore and the road transfer is included in the estimate.
AIRPORTS_BY_CITY = {
    "nagpur": {"name": "Dr. Babasaheb Ambedkar International Airport", "city": "Nagpur", "lat": 21.0922, "lon": 79.0472},
    "mumbai": {"name": "Chhatrapati Shivaji Maharaj International Airport", "city": "Mumbai", "lat": 19.0896, "lon": 72.8656},
    "pune": {"name": "Pune Airport", "city": "Pune", "lat": 18.5822, "lon": 73.9197},
    "delhi": {"name": "Indira Gandhi International Airport", "city": "Delhi", "lat": 28.5562, "lon": 77.1000},
    "new delhi": {"name": "Indira Gandhi International Airport", "city": "Delhi", "lat": 28.5562, "lon": 77.1000},
    "hyderabad": {"name": "Rajiv Gandhi International Airport", "city": "Hyderabad", "lat": 17.2403, "lon": 78.4294},
    "bengaluru": {"name": "Kempegowda International Airport", "city": "Bengaluru", "lat": 13.1986, "lon": 77.7066},
    "bangalore": {"name": "Kempegowda International Airport", "city": "Bengaluru", "lat": 13.1986, "lon": 77.7066},
    "chennai": {"name": "Chennai International Airport", "city": "Chennai", "lat": 12.9941, "lon": 80.1709},
    "kolkata": {"name": "Netaji Subhas Chandra Bose International Airport", "city": "Kolkata", "lat": 22.6547, "lon": 88.4467},
    "ahmedabad": {"name": "Sardar Vallabhbhai Patel International Airport", "city": "Ahmedabad", "lat": 23.0772, "lon": 72.6347},
    "jaipur": {"name": "Jaipur International Airport", "city": "Jaipur", "lat": 26.8242, "lon": 75.8122},
    "indore": {"name": "Devi Ahilya Bai Holkar Airport", "city": "Indore", "lat": 22.7218, "lon": 75.8011},
    "ujjain": {"name": "Devi Ahilya Bai Holkar Airport (Indore; road transfer required)", "city": "Indore", "lat": 22.7218, "lon": 75.8011},
    "bhopal": {"name": "Raja Bhoj Airport", "city": "Bhopal", "lat": 23.2875, "lon": 77.3374},
    "goa": {"name": "Manohar International Airport (Mopa)", "city": "North Goa", "lat": 15.7443, "lon": 73.8606},
    "panaji": {"name": "Manohar International Airport (Mopa)", "city": "North Goa", "lat": 15.7443, "lon": 73.8606},
    "margao": {"name": "Dabolim Airport", "city": "South Goa", "lat": 15.3808, "lon": 73.8314},
}

# Static route values are retained only for the explicitly configured route.
# They are not live fares, schedules or availability.
ROUTE_FARE_REFERENCES = {
    ("nagpur", "goa"): {
        "road_distance_km": 1012,
        "train_distance_km": 1516,
        "train_3ac_one_way": 1735,
        "train_sleeper_one_way": 670,
        "train_2ac_one_way": 2480,
        "bus_one_way": 3500,
        "flight_one_way": 5609,
        "train_hours": 27,
        "bus_hours": 26,
        "flight_hours": 5.5,
        "source_note": "Static Nagpur-Goa planning reference; not checked against live fares or availability."
    }
}

GEOCODE_CACHE_FILE = BASE_DIR / ".city_geocode_cache.json"
ROUTE_CACHE_FILE = BASE_DIR / ".road_route_cache.json"
GEOCODE_CACHE = {}
ROUTE_CACHE = {}
GEOCODE_LAST_REQUEST = 0.0
ROUTE_LAST_REQUEST = 0.0

for cache_path, cache_target in (
    (GEOCODE_CACHE_FILE, "geocode"),
    (ROUTE_CACHE_FILE, "route"),
):
    try:
        if cache_path.exists():
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                if cache_target == "geocode":
                    GEOCODE_CACHE = loaded
                else:
                    ROUTE_CACHE = loaded
    except (OSError, json.JSONDecodeError):
        pass


def normalized_city(value):
    value = re.sub(r"\s+", " ", str(value).strip().lower())
    aliases = {
        "panjim": "panaji", "margoa": "margao", "madgaon": "margao",
        "bombay": "mumbai", "bengalore": "bengaluru",
        "calcutta": "kolkata", "madras": "chennai",
    }
    return aliases.get(value, value)


def _save_cache(path, data):
    try:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def geocode_city(city):
    """Find an Indian city centroid; cache results and respect Nominatim limits."""
    global GEOCODE_LAST_REQUEST
    key = normalized_city(city)
    if key in CITY_COORDINATES:
        return CITY_COORDINATES[key]
    cached = GEOCODE_CACHE.get(key)
    if isinstance(cached, list) and len(cached) == 2:
        return float(cached[0]), float(cached[1])

    wait_for = 1.1 - (time.monotonic() - GEOCODE_LAST_REQUEST)
    if wait_for > 0:
        time.sleep(wait_for)

    # The planner is designed for Indian trips. Adding India helps prevent
    # ambiguous city names from resolving to a city in another country.
    query = city.strip()
    if "," not in query and "india" not in query.lower():
        query = f"{query}, India"
    params = urlencode({
        "q": query, "format": "jsonv2", "limit": 5,
        "addressdetails": 1, "countrycodes": "in"
    })
    request = Request(
        "https://nominatim.openstreetmap.org/search?" + params,
        headers={
            "User-Agent": "TravelMateMultiAgentPlanner/10.4 (student educational travel planner)",
            "Accept": "application/json",
            "Referer": "http://localhost:5173/",
        },
    )
    try:
        with urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
        GEOCODE_LAST_REQUEST = time.monotonic()
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        raise ValueError(
            f"Could not look up '{city}'. Check your internet connection and city spelling, then try again. Details: {str(error)[:140]}"
        )

    if not data:
        raise ValueError(
            f"City '{city}' was not found in India. Enter the city with its state, for example 'Aurangabad, Maharashtra'."
        )

    # Prefer a city/town/municipality result over a similarly named road or POI.
    preferred = None
    for item in data:
        address = item.get("address", {})
        place_type = str(item.get("type", "")).lower()
        if any(address.get(k) for k in ("city", "town", "municipality", "village")) or place_type in {"city", "town", "municipality"}:
            preferred = item
            break
    chosen = preferred or data[0]
    try:
        coords = (float(chosen["lat"]), float(chosen["lon"]))
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"Location lookup returned unusable coordinates for '{city}'. Add its state name and try again.")

    GEOCODE_CACHE[key] = list(coords)
    _save_cache(GEOCODE_CACHE_FILE, GEOCODE_CACHE)
    return coords


def haversine_coords_km(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def haversine_km(origin, destination):
    return haversine_coords_km(geocode_city(origin), geocode_city(destination))


def get_route_reference(origin, destination):
    a, b = normalized_city(origin), normalized_city(destination)
    return ROUTE_FARE_REFERENCES.get((a, b)) or ROUTE_FARE_REFERENCES.get((b, a))


def get_road_route(origin_coords, destination_coords):
    """Try OSRM for road distance/time; fall back to a conservative formula."""
    global ROUTE_LAST_REQUEST
    key = "|".join(f"{v:.4f}" for v in (*origin_coords, *destination_coords))
    cached = ROUTE_CACHE.get(key)
    if isinstance(cached, dict) and cached.get("distance_km") and cached.get("duration_hours"):
        return cached, "OSRM road route (cached)"

    wait_for = 1.1 - (time.monotonic() - ROUTE_LAST_REQUEST)
    if wait_for > 0:
        time.sleep(wait_for)
    lon1, lat1 = origin_coords[1], origin_coords[0]
    lon2, lat2 = destination_coords[1], destination_coords[0]
    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{lon1},{lat1};{lon2},{lat2}?overview=false&alternatives=false&steps=false"
    )
    request = Request(url, headers={
        "User-Agent": "TravelMateMultiAgentPlanner/10.4 (educational travel planning app)",
        "Accept": "application/json",
    })
    try:
        with urlopen(request, timeout=18) as response:
            payload = json.loads(response.read().decode("utf-8"))
        ROUTE_LAST_REQUEST = time.monotonic()
        route = (payload.get("routes") or [])[0]
        result = {
            "distance_km": round(float(route["distance"]) / 1000, 1),
            "duration_hours": round(float(route["duration"]) / 3600, 1),
        }
        if result["distance_km"] > 0:
            ROUTE_CACHE[key] = result
            _save_cache(ROUTE_CACHE_FILE, ROUTE_CACHE)
            return result, "OSRM road route"
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError):
        pass

    straight = haversine_coords_km(origin_coords, destination_coords)
    fallback = {
        "distance_km": round(straight * 1.28, 1),
        "duration_hours": round(max(1.0, straight * 1.28 / 52), 1),
    }
    return fallback, "Estimated road distance (routing service unavailable)"


# ============================================================
# 8. DETERMINISTIC TRANSPORT PRICING
# ============================================================

def estimate_private_car_round_trip(distance_one_way_km):
    """Own-car estimate per vehicle; rental and driver costs are excluded."""
    round_trip_km = distance_one_way_km * 2
    fuel_cost = (round_trip_km / 14.0) * 105.0
    toll_cost = max(300, round_trip_km * 1.25)
    return round((fuel_cost + toll_cost) * 1.10 / 100) * 100


def airport_for_city(city):
    return AIRPORTS_BY_CITY.get(normalized_city(city))


def airport_transfer_km(city, airport):
    city_coords = geocode_city(city)
    airport_coords = (airport["lat"], airport["lon"])
    # City-centre to airport road transfer planning allowance.
    return max(0.0, haversine_coords_km(city_coords, airport_coords) * 1.25)


def calculate_transport_estimates(origin, destination, travelers):
    """Return deterministic round-trip planning estimates; never live quotes."""
    route = get_route_reference(origin, destination)
    origin_coords = geocode_city(origin)
    destination_coords = geocode_city(destination)
    straight_distance = haversine_coords_km(origin_coords, destination_coords)
    if straight_distance <= 1:
        raise ValueError("Origin and destination appear to be the same city. Enter two different cities.")

    if route:
        road_distance = float(route["road_distance_km"])
        train_distance = float(route["train_distance_km"])
        road_hours = max(1.0, road_distance / 52)
        train_hours = float(route["train_hours"])
        bus_hours = float(route["bus_hours"])
        train_one_way = float(route["train_3ac_one_way"])
        bus_one_way = float(route["bus_one_way"])
        route_note = route["source_note"]
        road_source = "Configured route reference"
    else:
        road_result, road_source = get_road_route(origin_coords, destination_coords)
        road_distance = road_result["distance_km"]
        road_hours = road_result["duration_hours"]
        # Rail network path length is not available from a road-routing API.
        # This multiplier is an explicitly approximate rail-distance proxy.
        train_distance = straight_distance * 1.43
        # Budget-travel estimates: Sleeper (SL) rail and ordinary/non-AC
        # bus assumptions. These are planning estimates, not quoted fares.
        # The earlier 3AC-style rail and mid-range bus multipliers made
        # low-budget journeys look unnecessarily expensive.
        train_one_way = max(180.0, train_distance * 0.72 + 50.0)
        bus_one_way = max(250.0, road_distance * 1.05 + 50.0)
        train_hours = max(3.0, train_distance / 54 + 0.8)
        bus_hours = max(3.0, road_distance / 42 + 1.5)
        route_note = (
            "City coordinates were geocoded automatically. Road distance/time uses OSRM when available; "
            "rail distance, Sleeper Class train fare and ordinary/non-AC bus fare are planning estimates, not confirmed routes or live fares."
        )

    # Route-specific low-cost reference: Nagpur (NGP) to Ujjain (UJN).
    # Public route listings show Sleeper fares around ₹365-₹385 one way.
    # Use ₹365 as an indicative per-adult, one-way planning reference; it is
    # NOT a live IRCTC quote and may vary by train, date, quota and availability.
    route_key = (normalized_city(origin), normalized_city(destination))
    reverse_route_key = (route_key[1], route_key[0])
    if route_key in {("nagpur", "ujjain"), ("ujjain", "nagpur")}:
        train_distance = 579.0
        train_one_way = 365.0
        train_hours = 10.3
        bus_one_way = 500.0
        bus_hours = max(10.5, road_distance / 42 + 1.5)
        route_note = (
            "Nagpur-Ujjain route-specific budget reference: Sleeper Class fare planning value ₹365 per adult one way, "
            "based on publicly listed route fare references (not live booking data). Verify the selected train, date, "
            "quota, reservation charges and availability on IRCTC before payment. Bus value is an indicative non-AC estimate."
        )

    # Flight estimate uses mapped airports where possible and includes
    # city-to-airport road transfers. It never claims that a direct flight exists.
    origin_airport = airport_for_city(origin)
    destination_airport = airport_for_city(destination)
    if origin_airport and destination_airport:
        origin_transfer = airport_transfer_km(origin, origin_airport)
        destination_transfer = airport_transfer_km(destination, destination_airport)
        airport_air_distance = haversine_coords_km(
            (origin_airport["lat"], origin_airport["lon"]),
            (destination_airport["lat"], destination_airport["lon"]),
        )
        flight_one_way = max(3500.0, airport_air_distance * 5.0)
        flight_hours = max(2.5, airport_air_distance / 650 + 2.5)
        flight_hours += (origin_transfer + destination_transfer) / 45
        flight_description = (
            f"Planning estimate via {origin_airport['name']} and {destination_airport['name']}; "
            "includes estimated city-airport transfers. Flight route and connections are not checked."
        )
        flight_consideration = (
            "No airline timetable, direct-flight availability or live airfare is checked. "
            "The destination airport may be in a nearby city."
        )
        flight_airport_note = {
            "origin_airport": origin_airport["name"],
            "destination_airport": destination_airport["name"],
            "origin_transfer_km": round(origin_transfer),
            "destination_transfer_km": round(destination_transfer),
        }
    else:
        flight_one_way = max(3500.0, straight_distance * 5.0)
        flight_hours = max(2.5, straight_distance / 650 + 2.5)
        flight_description = "Generic air-distance budget placeholder only; airport access and flight route are not mapped."
        flight_consideration = "Do not treat this as a bookable flight option. Check airports, connections, transfers and live fares separately."
        flight_airport_note = {"airport_mapping": "Not available for one or both cities"}

    train_total = round(train_one_way * 2 * travelers)
    bus_total = round(bus_one_way * 2 * travelers)
    flight_total = round(flight_one_way * 2 * travelers)
    car_total = estimate_private_car_round_trip(road_distance)

    options = [
        {
            "mode": "Train", "estimated_cost": train_total,
            "one_way_hours": round(train_hours, 1),
            "one_way_road_distance_km": None,
            "fare_basis": ("Indicative Nagpur-Ujjain Sleeper Class route reference: ₹365 per person one way; not a live railway quote" if {normalized_city(origin), normalized_city(destination)} == {"nagpur", "ujjain"} else "Indicative Sleeper Class (SL) budget estimate; not a railway fare quote"),
            "pricing_unit": f"Round-trip total for {travelers} traveller(s)",
            "availability_status": "Not checked",
            "description": ("Low-cost Sleeper Class estimate using a public Nagpur-Ujjain route fare reference. Actual train, date-specific fare, quota and seat availability are not verified." if {normalized_city(origin), normalized_city(destination)} == {"nagpur", "ujjain"} else "Low-cost Sleeper Class (SL) planning estimate. Actual train, route, quota, class availability and fare are not verified."),
            "advantage": "Often economical for long-distance journeys.",
            "consideration": "Check IRCTC or an authorised booking provider for train availability, timetable and exact fare."
        },
        {
            "mode": "Bus", "estimated_cost": bus_total,
            "one_way_hours": round(bus_hours, 1),
            "one_way_road_distance_km": round(road_distance),
            "fare_basis": "Indicative ordinary/non-AC bus budget estimate; not an operator quote",
            "pricing_unit": f"Round-trip total for {travelers} traveller(s)",
            "availability_status": "Not checked",
            "description": "Low-cost ordinary/non-AC bus planning estimate based on road distance; actual operator and seat type are not verified.",
            "advantage": "Can be flexible where intercity bus services operate.",
            "consideration": "Direct service, operator, seat type and actual duration are not verified."
        },
        {
            "mode": "Flight", "estimated_cost": flight_total,
            "one_way_hours": round(flight_hours, 1),
            "one_way_road_distance_km": None,
            "fare_basis": "Indicative economy air-distance budget estimate; not an airline quote",
            "pricing_unit": f"Round-trip total for {travelers} traveller(s)",
            "availability_status": "Not checked - route not confirmed",
            "airport_details": flight_airport_note,
            "description": flight_description,
            "advantage": "Can reduce long-distance travel time if a suitable service operates.",
            "consideration": flight_consideration
        },
        {
            "mode": "Car", "estimated_cost": car_total,
            "one_way_hours": round(road_hours, 1),
            "one_way_road_distance_km": round(road_distance),
            "fare_basis": "Own-car fuel, toll and 10% contingency estimate",
            "pricing_unit": "Round-trip total per vehicle (not per person)",
            "availability_status": "Road route estimated; live traffic not checked",
            "description": f"Own-vehicle estimate using {road_source}; includes fuel, toll allowance and contingency.",
            "advantage": "Flexible departure and local travel.",
            "consideration": "Rental, driver, parking, repairs and overnight stops are excluded."
        }
    ]
    for option in options:
        option["price_status"] = "Estimated planning price - not a confirmed live fare"
        option["within_transport_budget"] = None

    return {
        "options": options,
        "road_distance_km": round(road_distance),
        "train_distance_km": round(train_distance),
        "straight_line_distance_km": round(straight_distance),
        "road_time_hours": round(road_hours, 1),
        "road_distance_source": road_source,
        "source_note": route_note,
    }


# ============================================================
# 9. TRANSPORT OPTIONS API
# ============================================================

@app.post("/api/trips/transport-options")
def get_transport_options(request: TransportOptionsRequest):
    try:
        if normalized_city(request.origin) == normalized_city(request.destination):
            raise HTTPException(status_code=400, detail="Origin and destination cannot be the same city.")

        result = calculate_transport_estimates(request.origin, request.destination, request.travelers)
        budget = request.budget or 0
        # Keep a realistic ceiling for transport, while always checking the
        # complete group budget separately. This is a planning guide, not a fare.
        transport_percentage = 50 if 0 < budget <= 5000 else 35
        transport_guide = round(budget * transport_percentage / 100) if budget else 0
        for option in result["options"]:
            option["within_transport_budget"] = None if not budget else option["estimated_cost"] <= transport_guide
            option["fits_total_trip_budget"] = None if not budget else option["estimated_cost"] <= budget
            option["remaining_after_transport"] = None if not budget else round(budget - option["estimated_cost"], 2)
            option["transport_share_of_total_budget"] = (
                None if not budget else round(option["estimated_cost"] / budget * 100, 1)
            )
            if budget and option["estimated_cost"] > budget:
                option["budget_message"] = "Transport alone exceeds the complete trip budget. Do not select this option for this budget."
            elif budget and option["estimated_cost"] > budget * 0.65:
                option["budget_message"] = "Transport may fit, but very little money will remain for food, stay and local travel."
            elif budget:
                option["budget_message"] = "Some budget remains for other trip expenses; confirm actual fares before booking."
            else:
                option["budget_message"] = "Enter your total trip budget to check affordability."

        research = tavily_search(
            f"Transport route information from {request.origin} to {request.destination}, India",
            "transport", max_results=3
        )
        return {
            "success": True,
            "origin": request.origin,
            "destination": request.destination,
            "travelers": request.travelers,
            "options": result["options"],
            "transport_budget_guide": transport_guide,
            "transport_budget_percentage": transport_percentage,
            "budget_context": (
                "The user's budget is the complete trip budget for all travellers. "
                "The transport allowance percentage is 50% for budgets up to ₹5,000 and 35% otherwise; "
                "this guide is only a suggestion. fits_total_trip_budget "
                "checks whether transport alone exceeds the complete budget."
            ),
            "pricing_method": "Deterministic Python budget-class planning formulas; Groq never calculates ticket prices.",
            "route_distance": {
                "road_km": result["road_distance_km"],
                "train_km_estimate": result["train_distance_km"],
                "straight_line_km": result["straight_line_distance_km"],
                "road_time_hours_estimate": result["road_time_hours"],
                "road_source": result["road_distance_source"],
            },
            "fare_reference_note": result["source_note"],
            "route_resolution": "Automatic Indian city geocoding with local caching; road routing uses OSRM when available; other transport values remain estimates.",
            "map_data_attribution": "© OpenStreetMap contributors (ODbL); road routing via OSRM when available.",
            "pricing_note": (
                "Train uses an indicative Sleeper Class (SL) budget assumption and bus uses an ordinary/non-AC budget assumption. "
                "Train, bus and flight amounts are indicative round-trip planning estimates for all travellers, not live fares. "
                "Car is an own-vehicle round-trip cost, not a per-person ticket. Availability and schedules are not checked."
            ),
            "web_research": {
                "enabled": bool(os.getenv("TAVILY_API_KEY", "").strip()),
                "status": "success" if research["success"] else "unavailable",
                "sources": research["results"],
                "notice": "Search references do not confirm fares, routes or seat availability."
            }
        }
    except HTTPException:
        raise
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except Exception:
        logger.exception("Transport options endpoint failed")
        raise HTTPException(
            status_code=503,
            detail="Transport estimates are temporarily unavailable. Check your internet connection and try again."
        )


# ============================================================
# 10. TRAVEL FEASIBILITY
# ============================================================

def calculate_travel_constraints(trip):
    """Keep the complete itinerary (including transit) within trip['days']."""
    days = int(trip["days"])
    one_way_hours = float(trip["oneWayTravelHours"])

    # For journeys of 4+ hours, conservatively reserve one calendar day per
    # direction. Journeys over 24 hours may need multiple days per direction.
    # Crucially, these days are taken FROM the requested duration, never added.
    travel_days_per_leg = (
        max(1, math.ceil(one_way_hours / 24))
        if one_way_hours >= 4 else 0
    )
    required_travel_days = travel_days_per_leg * 2
    travel_legs_fit = days >= required_travel_days

    # For short journeys, arrival and departure can share sightseeing days.
    partial_sightseeing_days = (
        1 if days == 1 and travel_days_per_leg == 0
        else 2 if travel_days_per_leg == 0 and days > 1
        else 0
    )
    full_sightseeing_days = max(
        0, days - required_travel_days - partial_sightseeing_days
    )
    trip_feasible = travel_legs_fit
    has_full_sightseeing_day = full_sightseeing_days > 0
    sightseeing_feasible = travel_legs_fit and has_full_sightseeing_day

    recommended_minimum_days = max(
        2, required_travel_days + (3 if travel_days_per_leg == 0 else 1)
    )
    comfortable_trip_days = max(
        recommended_minimum_days,
        required_travel_days + (4 if travel_days_per_leg == 0 else 2)
    )
    return_start_day = (
        days - travel_days_per_leg + 1
        if travel_days_per_leg and trip_feasible
        else (days if travel_days_per_leg == 0 else None)
    )

    warnings = []
    if not trip_feasible:
        warnings.append(
            f"Your selected {days}-day trip is too short for both journeys. "
            f"The estimated outbound and return travel require about "
            f"{required_travel_days} calendar day(s) in total. The itinerary "
            "will still contain exactly the requested number of days; the "
            "return journey cannot be fitted into this duration. Choose faster "
            "transport or increase the trip duration."
        )
    elif full_sightseeing_days == 0:
        warnings.append(
            "Both travel legs fit in the selected duration, but there is no complete sightseeing day. "
            "Any sightseeing would be limited to partial arrival/departure time."
        )

    if one_way_hours > 24:
        warnings.append(
            "Each one-way journey takes more than 24 hours; verify the actual "
            "service schedule and allow for possible delays."
        )
    if full_sightseeing_days == 1:
        warnings.append(
            "Only one complete sightseeing day is available; the trip may feel rushed."
        )

    return {
        "one_way_hours": one_way_hours,
        "round_trip_hours": one_way_hours * 2,
        "travel_days_per_leg": travel_days_per_leg,
        "outbound_travel_days": travel_days_per_leg,
        "return_travel_days": travel_days_per_leg,
        "required_travel_days": required_travel_days,
        # Retained for compatibility with existing frontend code. Transit is
        # now always included in the user-requested total duration.
        "destination_days_only": False,
        "total_calendar_days_including_travel": days,
        "trip_feasible": trip_feasible,
        "travel_legs_fit": travel_legs_fit,
        "has_full_sightseeing_day": has_full_sightseeing_day,
        "sightseeing_feasible": sightseeing_feasible,
        "trip_status": (
            "travel_and_sightseeing_fit" if sightseeing_feasible
            else "travel_fits_but_no_full_sightseeing_day" if travel_legs_fit
            else "travel_legs_do_not_fit"
        ),
        "full_sightseeing_days": full_sightseeing_days,
        "partial_sightseeing_days": partial_sightseeing_days,
        "recommended_minimum_days": recommended_minimum_days,
        "comfortable_trip_days": comfortable_trip_days,
        "return_start_day": return_start_day,
        "warnings": warnings
    }


def build_day_schedule(start_date, days, constraints):
    """Build exactly the requested number of dated days, including transit."""
    start = datetime.strptime(start_date, "%Y-%m-%d").date()
    travel_days = constraints["travel_days_per_leg"]
    feasible = constraints["trip_feasible"]
    return_start = constraints["return_start_day"]
    result = []

    # Do not extend this loop for long-distance journeys. `days` is the
    # complete trip duration entered by the user, not destination-only days.
    for day_number in range(1, int(days) + 1):
        current_date = start + timedelta(days=day_number - 1)

        if travel_days == 0:
            if days == 1:
                role = "Outbound and return transfers - limited sightseeing"
                is_outbound, is_return, is_sightseeing = True, True, True
            elif day_number == 1:
                role = "Arrival transfer and nearby sightseeing"
                is_outbound, is_return, is_sightseeing = True, False, True
            elif day_number == days:
                role = "Nearby sightseeing and return transfer"
                is_outbound, is_return, is_sightseeing = False, True, True
            else:
                role = "Full sightseeing day"
                is_outbound, is_return, is_sightseeing = False, False, True
        elif day_number <= travel_days:
            role = "Outbound travel"
            is_outbound, is_return, is_sightseeing = True, False, False
        elif feasible and return_start is not None and day_number >= return_start:
            role = "Return travel"
            is_outbound, is_return, is_sightseeing = False, True, False
        elif not feasible:
            role = "Trip too short - return journey cannot fit"
            is_outbound, is_return, is_sightseeing = False, False, False
        else:
            role = "Full sightseeing day"
            is_outbound, is_return, is_sightseeing = False, False, True

        is_partial_sightseeing = bool(is_sightseeing and (is_outbound or is_return))
        result.append({
            "day": day_number,
            "date": current_date.strftime("%d %B %Y"),
            "iso_date": current_date.isoformat(),
            "role": role,
            "day_type": (
                "partial_travel_and_sightseeing" if is_partial_sightseeing
                else "outbound_travel" if is_outbound
                else "return_travel" if is_return
                else "sightseeing" if is_sightseeing
                else "travel_not_fitting"
            ),
            "is_outbound_travel": is_outbound,
            "is_return_travel": is_return,
            "is_sightseeing_day": is_sightseeing,
            "is_partial_sightseeing_day": is_partial_sightseeing
        })
    return result


# ============================================================
# 11. BUDGET CALCULATOR
# ============================================================

def calculate_budget(trip):
    """
    Allocate the group budget exactly, counting intercity transport once.

    Accommodation is allocated only when the schedule implies destination
    overnight stays. Transit days are not automatically counted as hotel nights.
    """
    total_paise = round(float(trip["budget"]) * 100)
    transport_paise = round(float(trip["transportCost"]) * 100)
    travelers = max(1, int(trip["travelers"]))
    days = max(1, int(trip["days"]))

    constraints = calculate_travel_constraints(trip)
    travel_days_per_leg = int(constraints["travel_days_per_leg"])
    if travel_days_per_leg == 0:
        # A short outbound/return journey can share the first/last days;
        # destination accommodation is normally needed between those days.
        destination_nights = max(0, days - 1)
    elif constraints["travel_legs_fit"]:
        # After the outbound travel block, the arrival day usually includes
        # an overnight stay. The final return block starts the next day.
        destination_nights = max(
            0, constraints["full_sightseeing_days"] + 1
        )
    else:
        # A return journey cannot be placed inside the requested duration.
        # Avoid pretending the incomplete schedule has a confirmed stay length.
        destination_nights = 0

    remaining_paise = max(0, total_paise - transport_paise)
    if total_paise <= 500000 and days <= 3:
        percentages = {
            "Accommodation": 0.30,
            "Food": 0.30,
            "Local Transport": 0.15,
            "Activities and Sightseeing": 0.05,
            "Emergency and Other Expenses": 0.20,
        }
    else:
        percentages = {
            "Accommodation": 0.35,
            "Food": 0.25,
            "Local Transport": 0.15,
            "Activities and Sightseeing": 0.15,
            "Emergency and Other Expenses": 0.10,
        }

    # If no destination overnight stay is expected, do not show an artificial
    # accommodation allowance. Redistribute that share proportionally.
    if destination_nights == 0:
        percentages["Accommodation"] = 0.0
        other_total = sum(
            value for key, value in percentages.items()
            if key != "Accommodation"
        )
        if other_total:
            for key in percentages:
                if key != "Accommodation":
                    percentages[key] /= other_total

    categories_paise = {}
    items = list(percentages.items())
    unallocated = remaining_paise
    for index, (name, percentage) in enumerate(items):
        if index == len(items) - 1:
            amount = unallocated
        else:
            amount = min(round(remaining_paise * percentage), unallocated)
        categories_paise[name] = amount
        unallocated -= amount

    if unallocated:
        categories_paise["Emergency and Other Expenses"] += unallocated

    categories = {
        name: amount / 100 for name, amount in categories_paise.items()
    }
    category_total_paise = sum(categories_paise.values())
    planned_total_paise = transport_paise + category_total_paise
    budget_exceeded = transport_paise > total_paise
    remaining_after_allocation_paise = max(
        0, total_paise - planned_total_paise
    )

    category_percentages = {
        name: round(amount / total_paise * 100, 1) if total_paise else 0.0
        for name, amount in categories_paise.items()
    }
    transport_percentage = (
        round(transport_paise / total_paise * 100, 1)
        if total_paise else 0.0
    )

    if budget_exceeded:
        budget_status = "over_budget_transport"
    elif transport_paise >= total_paise * 0.75:
        budget_status = "very_limited_after_transport"
    elif transport_paise >= total_paise * 0.50:
        budget_status = "tight_after_transport"
    else:
        budget_status = "within_budget"

    accommodation_amount = categories_paise["Accommodation"] / 100
    return {
        "currency": "INR",
        "total_budget": total_paise / 100,
        "transport_cost": transport_paise / 100,
        "transport_percentage": transport_percentage,
        "remaining_after_transport": remaining_paise / 100,
        "categories": categories,
        "category_percentages_of_total": category_percentages,
        "actual_planned_total": planned_total_paise / 100,
        "remaining_after_allocation": remaining_after_allocation_paise / 100,
        "budget_exceeded_by": max(
            0, (transport_paise - total_paise) / 100
        ),
        "budget_exceeded": budget_exceeded,
        "budget_status": budget_status,
        "daily_non_transport_budget": remaining_paise / 100 / days,
        "daily_non_transport_budget_per_traveler": (
            remaining_paise / 100 / days / travelers
        ),
        "daily_budget_days": days,
        "daily_budget_basis": "all_calendar_days_including_travel",
        "destination_nights": destination_nights,
        "accommodation_budget_per_destination_night": (
            accommodation_amount / destination_nights
            if destination_nights else 0.0
        ),
        "accommodation_budget_per_night_per_traveler": (
            accommodation_amount / destination_nights / travelers
            if destination_nights else 0.0
        ),
        "cost_per_traveler": total_paise / 100 / travelers,
        "transport_cost_per_traveler": transport_paise / 100 / travelers,
        "category_costs_per_traveler": {
            name: amount / 100 / travelers
            for name, amount in categories_paise.items()
        },
        "allocation_label": "Suggested allocation, not confirmed actual spending",
    }


def create_budget_report(trip, budget_data):
    categories = budget_data["categories"]
    percentages = budget_data["category_percentages_of_total"]
    lines = [
        "# Complete Trip Budget Analysis",
        "",
        f"**Route:** {trip['origin']} → {trip['destination']}",
        f"**Total trip duration:** {trip['days']} day(s), including travel | **Travelers:** {trip['travelers']}",
        f"**Selected transport:** {trip['transportMode']}",
        "",
        "## Budget at a Glance",
        "",
        f"- **Total budget entered:** {format_inr(budget_data['total_budget'])}",
        f"- **Round-trip transport estimate:** {format_inr(budget_data['transport_cost'])} ({budget_data['transport_percentage']}% of total budget)",
        f"- **Money available after transport:** {format_inr(budget_data['remaining_after_transport'])}",
        f"- **Suggested total allocation:** {format_inr(budget_data['actual_planned_total'])}",
        f"- **Unallocated balance after the plan:** {format_inr(budget_data['remaining_after_allocation'])}",
        f"- **Average budget per traveler:** {format_inr(budget_data['cost_per_traveler'])}",
        f"- **Estimated destination overnight stays:** {budget_data['destination_nights']} night(s)",
        "",
        "## Suggested Expense Allocation",
        "",
        "| Expense category | Total allocation | Share of total budget | Per traveler guide |",
        "|---|---:|---:|---:|",
        f"| Transportation | {format_inr(budget_data['transport_cost'])} | {budget_data['transport_percentage']}% | {format_inr(budget_data['transport_cost_per_traveler'])} |",
        f"| Accommodation | {format_inr(categories['Accommodation'])} | {percentages['Accommodation']}% | {format_inr(budget_data['category_costs_per_traveler']['Accommodation'])} |",
        f"| Food | {format_inr(categories['Food'])} | {percentages['Food']}% | {format_inr(budget_data['category_costs_per_traveler']['Food'])} |",
        f"| Local transport | {format_inr(categories['Local Transport'])} | {percentages['Local Transport']}% | {format_inr(budget_data['category_costs_per_traveler']['Local Transport'])} |",
        f"| Activities and sightseeing | {format_inr(categories['Activities and Sightseeing'])} | {percentages['Activities and Sightseeing']}% | {format_inr(budget_data['category_costs_per_traveler']['Activities and Sightseeing'])} |",
        f"| Emergency and other expenses | {format_inr(categories['Emergency and Other Expenses'])} | {percentages['Emergency and Other Expenses']}% | {format_inr(budget_data['category_costs_per_traveler']['Emergency and Other Expenses'])} |",
        f"| **Total planned** | **{format_inr(budget_data['actual_planned_total'])}** | **{round(budget_data['actual_planned_total'] / max(1, budget_data['total_budget']) * 100, 1)}%** | — |",
        "",
        "## Daily Spending Guide",
        "",
        f"- **Average non-transport budget per calendar day for the group (all {trip['days']} days, including travel):** {format_inr(budget_data['daily_non_transport_budget'])}",
        f"- **Average non-transport budget per traveler per calendar day:** {format_inr(budget_data['daily_non_transport_budget_per_traveler'])}",
        "- This is a trip-wide calendar-day average, not a separate allowance for each sightseeing day. Actual spending will vary between travel days and destination days.",
        "",
        "## How to Read This Budget",
        "",
        "- Transportation is counted once as a separate round-trip amount.",
        "- The other categories divide only the money left after transportation.",
        "- The emergency category is a suggested reserve, not money that must be spent.",
        f"- **Accommodation guide per destination night (group):** {format_inr(budget_data['accommodation_budget_per_destination_night'])}, based on {budget_data['destination_nights']} estimated night(s).",
        "- Transit nights are not assumed to be hotel nights; confirm whether your actual travel schedule requires an overnight stay.",
        "- These figures are allocations, not verified hotel, restaurant, attraction or ticket quotes.",
    ]

    if budget_data["budget_exceeded"]:
        lines.extend([
            "",
            "## Budget Warning",
            "",
            f"The selected transport estimate alone is {format_inr(budget_data['budget_exceeded_by'])} above the entire trip budget.",
            "The remaining expense categories are therefore set to ₹0 in this calculation. Choose a cheaper transport option or increase the total budget.",
        ])
    elif budget_data["budget_status"] == "very_limited_after_transport":
        lines.extend([
            "",
            "## Budget Warning",
            "",
            "Transport uses at least 75% of the total budget. Accommodation, food and activities may be difficult to cover without increasing the budget or selecting cheaper transport.",
        ])
    elif budget_data["budget_status"] == "tight_after_transport":
        lines.extend([
            "",
            "## Budget Note",
            "",
            "Transport uses at least half of the total budget. Keep accommodation and activities economical and confirm actual costs before booking.",
        ])

    lines.extend([
        "",
        "## Money-Saving Suggestions",
        "",
        "- Compare more than one accommodation option and check the full stay cost.",
        "- Prefer public transport or shared rides for local travel where practical.",
        "- Check attraction entry fees and opening days before visiting.",
        "- Keep the emergency reserve available for unexpected expenses.",
        "- Confirm transport fares and availability with the official provider before paying.",
        "",
        "**Price disclaimer:** This is a planning allocation, not a live quote or confirmed booking price."
    ])
    return "\n".join(lines)


# ============================================================
# 12. AGENT 1 - DESTINATION RESEARCHER
# ============================================================

def destination_agent(state: TravelState):
    trip = state["trip"]
    web_context = state.get("web_research_text", "")

    prompt = f"""
You are a practical destination research assistant.

Origin: {trip['origin']}
Destination: {trip['destination']}
Duration: {trip['days']} days
Travelers: {trip['travelers']}
Interests: {', '.join(trip['interests'])}

WEB REFERENCES:
{web_context[:4000]}

Write a concise Markdown destination guide with:

# Destination Overview
# Top Attractions
# Experiences
# Nearby Attraction Groups
# Food and Local Experiences
# Practical Travel Tips

Rules:
- Use geographically sensible attraction groups.
- For Goa, use the correct name Basilica of Bom Jesus.
- Do not invent entry fees, opening times, exact walking distances or live prices.
- Do not claim two attractions are a short walk apart unless the supplied web references verify it.
- For special ceremonies such as Bhasma Aarti, tell users to verify current booking, entry rules and timing with the official temple source.
- Do not write a day-by-day itinerary.
- Never recommend walking on railway tracks or trespassing.
- Recommend only authorized access to remote attractions.
- Keep the guide concise and complete.
"""

    try:
        model = get_groq_model(650)
        result = ask_groq(model, prompt)
        return {"destinations": result[:4500]}
    except Exception:
        logger.exception("Destination research agent failed")
        fallback = (
            f"# Destination Overview\n\n"
            f"Explore {trip['destination']} using official tourism information "
            "and locally verified visitor guidance.\n\n"
            "## Practical Travel Tips\n"
            "- Verify attraction opening days, entry rules and local transport before visiting.\n"
            "- Prefer official tourism and attraction websites for current information.\n"
            "- The AI destination guide was unavailable for this request; please retry later. "
        )
        errors = list(state.get("agent_errors", []))
        errors.append("Destination Guide could not be generated; a safe fallback was shown.")
        return {"destinations": fallback, "agent_errors": errors}


# ============================================================
# 13. AGENT 2 - BUDGET PLANNER
# ============================================================

def budget_agent(state: TravelState):
    report = create_budget_report(
        state["trip"],
        state["budget_data"]
    )

    return {
        "budget_data": state["budget_data"],
        "budget_plan": report
    }


# ============================================================
# 14. AGENT 3 - WEATHER ANALYST
# ============================================================

def weather_agent(state: TravelState):
    trip = state["trip"]

    prompt = f"""
You are a seasonal weather travel adviser.

Destination: {trip['destination']}
Trip departure date: {trip['startDate']}
Destination sightseeing dates: {', '.join(item['date'] for item in state.get('day_schedule', []) if item['is_sightseeing_day']) or 'Not available'}
Total trip duration: {trip['days']} day(s), including outbound/return travel

Write a short Markdown report with:

# Seasonal Expectations
# Outdoor Activities
# What to Pack
# Weather Precautions
# Indoor Alternatives

Rules:
- You do not have a verified live weather forecast.
- Do not invent exact temperatures or daily forecasts.
- Do not guarantee rain or sunshine.
- Tell the traveler to check a live forecast closer to departure.
- Use simple language.
"""

    try:
        model = get_groq_model(400)
        result = ask_groq(model, prompt)
        return {"weather_report": result[:2500]}
    except Exception:
        logger.exception("Weather agent failed")
        fallback = (
            "# Seasonal Weather Guidance\n\n"
            "A seasonal weather summary could not be generated for this request. "
            "Check a reliable weather forecast close to departure. Pack for the "
            "season, carry essential medication and water, and keep an indoor "
            "alternative in mind. This planner does not provide live forecasts."
        )
        errors = list(state.get("agent_errors", []))
        errors.append("Weather Guide could not be generated; a safe fallback was shown.")
        return {"weather_report": fallback, "agent_errors": errors}


# ============================================================
# 15. AGENT 4 - ITINERARY PLANNER
# ============================================================

def itinerary_agent(state: TravelState):
    """
    Groq supplies attraction ideas for actual sightseeing days only.
    Python creates the authoritative day-by-day schedule afterwards.
    """
    trip = state["trip"]
    sightseeing_days = [
        item for item in state["day_schedule"]
        if item["is_sightseeing_day"]
    ]
    if not sightseeing_days:
        return {"itinerary": ""}

    schedule_text = "\n".join(
        f"Day {item['day']} - {item['date']}"
        for item in sightseeing_days
    )
    destination_key = normalized_city(trip['destination'])
    sightseeing_area_guidance = (
        "For Goa, strictly keep each sightseeing day within ONE geographic area. "
        "Old Goa and Panaji can be combined. North Goa beaches (such as Baga and "
        "Calangute) belong on a separate day from Old Goa/Panaji. South Goa belongs "
        "on another separate day. Never schedule Old Goa, Panaji, Baga and Calangute "
        "all together in one day. With only one sightseeing day, choose Old Goa and "
        "Panaji OR one beach area, not both. With multiple sightseeing days, use a "
        "different geographic area on each day. "
        if destination_key == "goa" else
        "Keep each day within one compact neighborhood/area and avoid distant attractions."
    )

    prompt = f"""
You are a practical India destination activity adviser.

Destination: {trip['destination']}
Interests: {', '.join(trip['interests']) or 'general sightseeing'}
Number of travelers: {trip['travelers']}

These are the ONLY days available for sightseeing:
{schedule_text}

Destination research references:
{state.get('destinations', '')[:2200]}

Seasonal weather guidance:
{state.get('weather_report', '')[:700]}

Geographic planning rule:
{sightseeing_area_guidance}

Return ONLY one Markdown section for each listed sightseeing day.
Use exactly this heading format:
### Day N - Suggested sightseeing

For each day include:
**Morning:** one or two nearby attractions.
**Afternoon:** one nearby activity and a reasonable lunch break.
**Evening:** one relaxed activity in the same area.
**Travel tip:** a practical, cautious tip.

Rules:
- Do not mention or schedule outbound or return travel.
- Limit each day to a maximum of 3 major attractions/activities.
- Do not cross the destination between far-apart regions during one day.
- Do not invent opening hours, entry fees, bookings, transport schedules, walking distances or exact prices.
- Never claim an attraction is a short walk from another unless the supplied references verify the distance.
- Do not recommend railway tracks, trespassing or unsafe access.
- If a detail is uncertain, say to verify it with the official provider.
- Keep the response concise and realistic, with time for meals and rest.
"""
    try:
        model = get_groq_model(1200)
        result = ask_groq(model, prompt)
        return {"itinerary": result.strip()[:7000]}
    except Exception:
        logger.exception("Itinerary agent failed")
        errors = list(state.get("agent_errors", []))
        errors.append("Itinerary Planner could not generate suggestions; a basic day plan was used.")
        return {"itinerary": "", "agent_errors": errors}


# ============================================================
# 16. ITINERARY NORMALIZER
# ============================================================

def enforce_travel_days(
    itinerary_text,
    day_schedule,
    trip,
    constraints=None,
    faster_options=None,
    budget_data=None
):
    """Create one authoritative schedule; AI text is used only for sightseeing."""
    constraints = constraints or calculate_travel_constraints(trip)
    faster_options = faster_options or []
    budget_data = budget_data or calculate_budget(trip)

    text = (itinerary_text or "").replace("\r\n", "\n")
    headings = list(re.finditer(
        r"(?im)^\s*###\s*Day\s*(\d+)\b[^\n]*",
        text
    ))
    ai_days = {}
    for index, match in enumerate(headings):
        number = int(match.group(1))
        if number in ai_days:
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        ai_days[number] = text[match.start():end].strip()

    minimum_days = constraints["recommended_minimum_days"]
    comfortable_days = constraints["comfortable_trip_days"]
    feasible = constraints["trip_feasible"]

    lines = [
        "# Complete Travel Itinerary",
        "",
        "## Trip Summary",
        "",
        f"- **Route:** {trip['origin']} → {trip['destination']}",
        f"- **Total trip duration:** {trip['days']} day(s), including travel",
        f"- **Transport:** {trip['transportMode']}",
        f"- **Travel time entered:** approximately {trip['oneWayTravelHours']} hours one way",
        f"- **Travel feasibility:** {'Both travel legs fit in the selected duration' if feasible else 'The return journey does not fit in the selected duration'}",
        f"- **Full sightseeing days:** {constraints['full_sightseeing_days']}",
        f"- **Partial travel/sightseeing days:** {constraints.get('partial_sightseeing_days', 0)}",
        "",
        "## Is This Trip Duration Suitable?",
        "",
        f"- **Suggested minimum calendar duration:** {minimum_days} days (planning estimate)",
        f"- **More comfortable calendar duration:** {comfortable_days} days (planning estimate)",
    ]

    if not feasible:
        lines.extend([
            "",
            f"Your selected {trip['days']}-day trip is too short. The current travel-time estimate requires about {constraints['required_travel_days']} calendar days for the outbound and return journeys alone.",
            f"For this transport option, increase the trip to at least {minimum_days} days to allow one sightseeing day, or choose a faster transport option and compare its estimate below.",
        ])
    elif constraints["full_sightseeing_days"] == 0:
        lines.extend([
            "",
            "Both travel legs fit, but there is no complete sightseeing day. Consider extending the trip.",
        ])
    elif constraints["full_sightseeing_days"] == 1:
        lines.extend([
            "",
            "Only one full sightseeing day is available. This is possible but may feel rushed.",
        ])

    if faster_options:
        lines.extend(["", "### Faster transport options to compare", ""])
        for option in faster_options:
            lines.append(
                f"- **{option['mode']}:** approximately {option['one_way_hours']} hours one way; "
                f"round-trip planning estimate {format_inr(option['estimated_cost'])} for all {trip['travelers']} traveler(s)."
            )
        lines.append(
            "These are planning estimates, not live fares or confirmed schedules. Check the actual provider before changing your selection."
        )

    if constraints.get("partial_sightseeing_days", 0):
        lines.extend([
            "",
            "The first and/or last day includes a shorter journey and is treated as a partial day. Any sightseeing on those days is optional and depends on confirmed departure/arrival times.",
        ])

    lines.extend([
        "",
        "## Transportation Plan",
        "",
        "This plan does not contain confirmed train/bus/flight numbers, departure times, connections or seat availability. Follow the schedule shown on your confirmed ticket.",
        "",
        "## Day-by-Day Schedule",
        ""
    ])

    for day in day_schedule:
        number = day["day"]
        lines.extend([f"### Day {number} - {day['date']} - {day['role']}", ""])
        if day["is_sightseeing_day"]:
            lines.append(
                f"**Spending guide:** The trip-wide average is {format_inr(budget_data['daily_non_transport_budget'])} for the group per calendar day across all {trip['days']} trip days, including travel days. This is not an extra allowance for this sightseeing day; actual daily spending may be higher or lower. Intercity transport is counted separately."
            )
        else:
            lines.append(
                f"**Spending guide:** The non-transport budget is averaged across all {trip['days']} calendar days. Use the food and emergency allocations for transit-day meals and incidental costs; intercity transport is counted separately."
            )
        lines.append("")

        ai_section = ai_days.get(number, "")
        ai_section = re.sub(
            r"(?im)^\s*###\s*Day\s*\d+[^\n]*\n?",
            "",
            ai_section,
            count=1
        ).strip()
        if not ai_section:
            ai_section = (
                "**Morning:** Choose one attraction area close to your accommodation.\n\n"
                "**Afternoon:** Visit nearby places and allow time for lunch.\n\n"
                "**Evening:** Keep the evening relaxed.\n\n"
                "**Travel tip:** Verify opening hours and local travel time before leaving."
            )

        if day["is_outbound_travel"] and day["is_return_travel"]:
            lines.extend([
                f"**Plan:** Complete the outbound and return transfers between {trip['origin']} and {trip['destination']} only if your confirmed ticket times allow it.",
                "",
                "**Important:** Do not assume a full sightseeing day. With same-day return travel, visit nearby places only if there is enough confirmed free time; otherwise prioritise the journey.",
                "",
                "**Travel tip:** Check both ticket schedules and allow a generous buffer. A same-day round trip may be tiring.",
                ""
            ])
        elif day["is_outbound_travel"] and day["is_sightseeing_day"]:
            lines.extend([
                f"**Arrival plan:** Travel from {trip['origin']} towards {trip['destination']}.",
                "",
                "**Sightseeing:** Only use the following suggestions if your confirmed arrival time leaves enough time. Otherwise rest and begin sightseeing the next day.",
                "",
                ai_section,
                ""
            ])
        elif day["is_return_travel"] and day["is_sightseeing_day"]:
            lines.extend([
                "**Return plan:** Keep the day flexible and travel back according to your confirmed ticket.",
                "",
                "**Sightseeing:** Do not plan a fixed attraction before departure. Only consider a nearby activity if your ticket time leaves enough margin.",
                "",
                "**Travel tip:** Confirm the departure station, boarding time and local transfer before leaving.",
                ""
            ])
        elif day["is_outbound_travel"]:
            lines.extend([
                f"**Plan:** Travel from {trip['origin']} towards {trip['destination']}.",
                "",
                "**Morning / Afternoon / Evening:** Continue the journey according to the confirmed provider schedule. Allow time for transfers, meals and delays.",
                "",
                "**Travel tip:** Keep your ticket and identification accessible. Do not rely on estimated times in this planner.",
                ""
            ])
        elif day["is_return_travel"]:
            lines.extend([
                f"**Plan:** Travel from {trip['destination']} back to {trip['origin']}.",
                "",
                "**Morning / Afternoon / Evening:** Follow the confirmed return ticket schedule. No sightseeing is planned for this travel day.",
                "",
                "**Travel tip:** Reach the departure point with sufficient time and verify the departure location on your ticket.",
                ""
            ])
        elif day["role"].startswith("Trip too short"):
            lines.extend([
                "**Plan:** The return journey cannot be fitted into the duration you entered.",
                "",
                "**What this means:** The planner will not invent a return departure or pretend that you can return before reaching the destination.",
                "",
                f"**Recommendation:** Increase the duration to at least {minimum_days} days for this transport estimate, or compare a faster option above.",
                ""
            ])
        elif day["is_sightseeing_day"]:
            lines.extend([ai_section, ""])
        else:
            lines.extend([
                "**Plan:** Use this day for the short local transfer and rest.",
                "",
                "**Travel tip:** Confirm your local transfer arrangements before departure.",
                ""
            ])

    categories = budget_data["categories"]
    percentages = budget_data["category_percentages_of_total"]
    lines.extend([
        "## Complete Budget Breakdown",
        "",
        "| Expense category | Total estimate | Share of total budget |",
        "|---|---:|---:|",
        f"| Total trip budget | **{format_inr(budget_data['total_budget'])}** | 100% |",
        f"| Round-trip transport | {format_inr(budget_data['transport_cost'])} | {budget_data['transport_percentage']}% |",
        f"| Accommodation | {format_inr(categories['Accommodation'])} | {percentages['Accommodation']}% |",
        f"| Food | {format_inr(categories['Food'])} | {percentages['Food']}% |",
        f"| Local transport | {format_inr(categories['Local Transport'])} | {percentages['Local Transport']}% |",
        f"| Activities and sightseeing | {format_inr(categories['Activities and Sightseeing'])} | {percentages['Activities and Sightseeing']}% |",
        f"| Emergency and other expenses | {format_inr(categories['Emergency and Other Expenses'])} | {percentages['Emergency and Other Expenses']}% |",
        f"| **Total planned allocation** | **{format_inr(budget_data['actual_planned_total'])}** | **{round(budget_data['actual_planned_total'] / max(1, budget_data['total_budget']) * 100, 1)}%** |",
        "",
        f"- **Money available after transport:** {format_inr(budget_data['remaining_after_transport'])}",
        f"- **Average non-transport budget per calendar day (including travel days):** {format_inr(budget_data['daily_non_transport_budget'])}",
        f"- **Average non-transport budget per traveler per calendar day:** {format_inr(budget_data['daily_non_transport_budget_per_traveler'])}",
        f"- **Average budget per traveler for the complete trip:** {format_inr(budget_data['cost_per_traveler'])}",
        f"- **Remaining after all planned allocations:** {format_inr(budget_data['remaining_after_allocation'])}",
        "",
        "**Important:** The amounts are suggested allocations, not confirmed hotel, restaurant, activity or ticket prices. Transport is counted once, separately from daily expenses. The emergency reserve is not required spending.",
    ])

    if budget_data["budget_exceeded"]:
        lines.extend([
            "",
            "**Budget warning:** The selected transport estimate alone exceeds your total trip budget by "
            f"**{format_inr(budget_data['budget_exceeded_by'])}**. Increase the budget or choose a cheaper transport option."
        ])
    elif budget_data["budget_status"] in {"tight_after_transport", "very_limited_after_transport"}:
        lines.extend([
            "",
            "**Budget note:** Transport takes a large share of your budget. Check accommodation, meals and local transport prices carefully before booking."
        ])

    lines.extend([
        "",
        "## Important Travel Advice",
        "",
        "- Confirm actual fares, departure/arrival times and seat availability with the transport provider.",
        "- Confirm accommodation prices and availability before booking.",
        "- Check attraction opening hours and entry rules using official sources.",
        "- Keep some money aside for unexpected expenses.",
        "- The weather section is seasonal guidance, not a live forecast."
    ])

    return "\n".join(lines)


# ============================================================
# 17. BUILD LANGGRAPH
# ============================================================

def build_travel_graph():
    workflow = StateGraph(TravelState)

    workflow.add_node("destination_agent", destination_agent)
    workflow.add_node("budget_agent", budget_agent)
    workflow.add_node("weather_agent", weather_agent)
    workflow.add_node("itinerary_agent", itinerary_agent)

    workflow.set_entry_point("destination_agent")

    workflow.add_edge("destination_agent", "budget_agent")
    workflow.add_edge("budget_agent", "weather_agent")
    workflow.add_edge("weather_agent", "itinerary_agent")
    workflow.add_edge("itinerary_agent", END)

    return workflow.compile()


# ============================================================
# 18. BASIC API ROUTES
# ============================================================

@app.get("/")
def home():
    return {
        "success": True,
        "message": "Advanced Multi-Agent Travel Planner API is running!",
        "version": APP_VERSION
    }


@app.get("/api/health")
def health_check():
    return {
        "success": True,
        "message": "Backend is working!",
        "version": APP_VERSION,
        "tavily_configured": bool(
            os.getenv("TAVILY_API_KEY", "").strip()
        ),
        "groq_configured": bool(
            os.getenv("GROQ_API_KEY", "").strip()
        ),
        "pricing_engine": "Deterministic Python estimates",
        "city_lookup": "OpenStreetMap Nominatim with local cache",
        "road_routing": "OSRM with cached routes and distance fallback",
        "agent_fallbacks": True,
        "input_validation": "Enabled"
    }


@app.get("/api/tavily/test")
def test_tavily():
    if not os.getenv("TAVILY_API_KEY", "").strip():
        raise HTTPException(
            status_code=400,
            detail="TAVILY_API_KEY is missing from backend/.env"
        )

    result = tavily_search(
        "official tourism information India",
        "test",
        2
    )

    if not result["success"]:
        raise HTTPException(
            status_code=502,
            detail=f"Tavily search failed: {result['error']}"
        )

    return {
        "success": True,
        "message": "Tavily web search is connected!",
        "results": result["results"]
    }


@app.get("/api/groq/test")
def test_groq():
    try:
        model = get_groq_model(150)

        response = ask_groq(
            model,
            "Reply with exactly: Groq is connected successfully."
        )

        return {
            "success": True,
            "message": "Groq API connected successfully!",
            "groq_response": response
        }

    except Exception as error:
        message = str(error)
        logger.exception("Groq connectivity test failed")

        lowered = message.lower()
        if "429" in lowered or "rate_limit" in lowered:
            raise HTTPException(
                status_code=429,
                detail="Groq rate limit reached. Wait before trying again."
            )
        if "api key" in lowered or "authentication" in lowered or "401" in lowered:
            raise HTTPException(
                status_code=503,
                detail="Groq authentication failed. Check that GROQ_API_KEY is valid in backend/.env, then restart the backend."
            )

        raise HTTPException(
            status_code=503,
            detail="Groq is temporarily unavailable. Check GROQ_API_KEY, your network connection and the backend logs, then try again."
        )


# ============================================================
# 19. GENERATE COMPLETE TRIP
# ============================================================

@app.post("/api/trips/plan")
def plan_trip(trip: TripRequest):
    try:
        trip_data = trip.model_dump()

        if (
            normalized_city(trip_data["origin"])
            == normalized_city(trip_data["destination"])
        ):
            raise HTTPException(
                status_code=400,
                detail="Origin and destination cannot be the same city."
            )

        # Calculate the deterministic transport estimate again.
        # The frontend's selected amount is accepted as the chosen
        # option, but must be a valid positive amount.
        if trip_data["transportCost"] < 0:
            raise HTTPException(
                status_code=400,
                detail="Transport cost cannot be negative."
            )

        travel_constraints = calculate_travel_constraints(
            trip_data
        )

        day_schedule = build_day_schedule(
            trip_data["startDate"],
            trip_data["days"],
            travel_constraints
        )

        # Final guard: never return more calendar days than the user requested.
        if len(day_schedule) != trip_data["days"]:
            raise RuntimeError(
                "Internal schedule error: generated day count does not match requested duration."
            )

        budget_data = calculate_budget(trip_data)

        web_research = build_trip_web_research(trip_data)

        web_research_text = format_web_research_for_agents(
            web_research
        )

        graph = build_travel_graph()

        initial_state = {
            "trip": trip_data,
            "travel_constraints": travel_constraints,
            "day_schedule": day_schedule,
            "budget_data": budget_data,
            "web_research": web_research,
            "web_research_text": web_research_text,
            "agent_errors": []
        }

        result = graph.invoke(initial_state)

        warnings = list(
            travel_constraints["warnings"]
        )

        if budget_data["budget_exceeded"]:
            warnings.append(
                "Transportation alone exceeds the complete trip budget."
            )

        if budget_data["remaining_after_transport"] < 1000:
            warnings.append(
                "After intercity transport, less than ₹1,000 remains for the whole group. Use free sightseeing, simple meals and shared/local transport; the budget may still be insufficient for accommodation."
            )

        if (
            trip_data["budget"] <= 5000
            and trip_data["travelers"] >= 2
            and budget_data["destination_nights"] > 0
            and budget_data["categories"].get("Accommodation", 0) < 1000
        ):
            warnings.append(
                f"The suggested accommodation allocation is only {format_inr(budget_data['categories'].get('Accommodation', 0))} for the entire group. This may not secure a room for the full stay. Verify a dormitory/dharamshala price before travelling, or increase the budget; the planner cannot guarantee accommodation at this amount."
            )

        if web_research["status"] != "success":
            warnings.append(
                "Web research was incomplete or unavailable. The trip plan can still be generated using available planning logic."
            )

        agent_errors = list(result.get("agent_errors", []))
        warnings.extend(agent_errors)
        ai_status = "success" if not agent_errors else "partial"

        # Find deterministic transport options that are faster than the
        # selected mode. Their prices remain estimates, never live quotes.
        faster_options = []
        warnings_for_transport = None
        try:
            all_transport_options = calculate_transport_estimates(
                trip_data["origin"],
                trip_data["destination"],
                trip_data["travelers"]
            )["options"]
            faster_options = sorted(
                [
                    option for option in all_transport_options
                    if option["one_way_hours"] < trip_data["oneWayTravelHours"]
                    and option["mode"] != trip_data["transportMode"]
                ],
                key=lambda option: option["one_way_hours"]
            )[:3]
        except Exception:
            # The selected price and duration were supplied by the frontend.
            # Optional comparisons must not prevent the plan from being built.
            logger.exception("Optional faster-transport comparison failed")
            warnings_for_transport = (
                "Alternative transport comparisons were unavailable. "
                "The selected transport details were still used."
            )

        if warnings_for_transport:
            warnings.append(warnings_for_transport)

        enforced_itinerary = enforce_travel_days(
            result["itinerary"],
            day_schedule,
            trip_data,
            travel_constraints,
            faster_options,
            budget_data
        )

        categories = budget_data["categories"]

        budget_summary = {
            "currency": "INR",
            "total_budget": budget_data["total_budget"],
            "transport": budget_data["transport_cost"],
            "accommodation": categories["Accommodation"],
            "food": categories["Food"],
            "local_transport": categories["Local Transport"],
            "activities": categories["Activities and Sightseeing"],
            "emergency": categories["Emergency and Other Expenses"],
            "planned_total": budget_data["actual_planned_total"],
            "remaining": budget_data["remaining_after_allocation"],
            "remaining_after_allocation": budget_data["remaining_after_allocation"],
            "transport_percentage": budget_data["transport_percentage"],
            "category_percentages": budget_data["category_percentages_of_total"],
            "budget_status": budget_data["budget_status"],
            "remaining_after_transport": (
                budget_data["remaining_after_transport"]
            ),
            "within_budget": not budget_data["budget_exceeded"],
            "budget_exceeded_by": budget_data["budget_exceeded_by"],
            "daily_non_transport_budget": (
                budget_data["daily_non_transport_budget"]
            ),
            "daily_non_transport_budget_per_traveler": (
                budget_data["daily_non_transport_budget_per_traveler"]
            ),
            "daily_budget_days": budget_data["daily_budget_days"],
            "daily_budget_basis": budget_data["daily_budget_basis"],
            "destination_nights": budget_data["destination_nights"],
            "accommodation_budget_per_destination_night": budget_data["accommodation_budget_per_destination_night"],
            "accommodation_budget_per_night_per_traveler": budget_data["accommodation_budget_per_night_per_traveler"],
            "cost_per_traveler": budget_data["cost_per_traveler"],
            "transport_cost_per_traveler": budget_data["transport_cost_per_traveler"],
            "category_costs_per_traveler": budget_data["category_costs_per_traveler"],
            "allocation_label": "Suggested allocation, not confirmed actual spending"
        }

        return {
            "success": True,
            "message": "Travel plan generated successfully!",
            "trip": trip_data,
            "transportation": {
                "mode": trip.transportMode,
                "estimated_round_trip_cost": trip.transportCost,
                "estimated_one_way_travel_hours": (
                    trip.oneWayTravelHours
                ),
                "price_status": (
                    "Approximate estimate - not a confirmed live fare"
                )
            },
            "travel_analysis": {
                "travel_days_per_leg": (
                    travel_constraints["travel_days_per_leg"]
                ),
                "full_sightseeing_days": (
                    travel_constraints["full_sightseeing_days"]
                ),
                "partial_sightseeing_days": (
                    travel_constraints.get("partial_sightseeing_days", 0)
                ),
                "round_trip_hours": travel_constraints["round_trip_hours"],
                "destination_days_only": travel_constraints.get("destination_days_only", False),
                "total_calendar_days_including_travel": trip_data["days"],
                "requested_total_days": trip_data["days"],
                "scheduled_total_days": len(day_schedule),
                "trip_feasible": travel_constraints["trip_feasible"],
                "travel_legs_fit": travel_constraints["travel_legs_fit"],
                "has_full_sightseeing_day": travel_constraints["has_full_sightseeing_day"],
                "sightseeing_feasible": travel_constraints["sightseeing_feasible"],
                "trip_status": travel_constraints["trip_status"],
                "required_travel_days": travel_constraints["required_travel_days"],
                "recommended_minimum_days": travel_constraints["recommended_minimum_days"],
                "comfortable_trip_days": travel_constraints["comfortable_trip_days"],
                "faster_transport_options": faster_options,
                "day_schedule": day_schedule,
                "warnings": warnings
            },
            "budget_summary": budget_summary,
            "web_research": web_research,
            "ai_status": ai_status,
            "ai_errors": agent_errors,
            "agents": {
                "destination_guide": result["destinations"],
                "budget_breakdown": result["budget_plan"],
                "weather_guide": result["weather_report"],
                "itinerary": enforced_itinerary
            },
            "itinerary": enforced_itinerary,
            "disclaimer": (
                "Transport prices are approximate planning estimates, "
                "not live or confirmed fares. Route-distance formulas "
                "and reference fares are used. Verify actual fares, "
                "schedules, seat availability, hotel prices and opening "
                "times with providers before travelling. Weather "
                "information is seasonal guidance, not a live forecast."
            ),
            "notice": (
                "Groq does not calculate transport prices. Transport "
                "estimates are calculated by the Python pricing engine. "
                "Tavily search results are reference links only."
            )
        }

    except HTTPException:
        raise

    except Exception as error:
        message = str(error)

        if "429" in message or "rate_limit" in message.lower():
            raise HTTPException(
                status_code=429,
                detail=(
                    "Groq or Tavily rate limit reached. "
                    "Wait before generating another trip."
                )
            )

        # Keep internal exception details in server logs, not in API responses.
        logger.exception("Trip generation failed")

        lowered_message = message.lower()
        if "groq_api_key" in lowered_message or "authentication" in lowered_message or "401" in lowered_message:
            raise HTTPException(
                status_code=503,
                detail="AI service configuration or authentication failed. Check GROQ_API_KEY in backend/.env and restart the backend."
            )

        if "timeout" in lowered_message or "timed out" in lowered_message:
            raise HTTPException(
                status_code=504,
                detail="A travel service took too long to respond. Please try again in a moment."
            )

        if any(term in lowered_message for term in ("connectionerror", "connection refused", "network is unreachable")):
            raise HTTPException(
                status_code=503,
                detail="A required travel service could not be reached. Check your internet connection and try again."
            )

        raise HTTPException(
            status_code=500,
            detail="The travel plan could not be generated because of an unexpected backend error. Please try again. If the problem continues, check the backend logs."
        )
