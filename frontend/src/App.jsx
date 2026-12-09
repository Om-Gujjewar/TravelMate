import { useState } from "react";

import ReactMarkdown from "react-markdown";

import remarkGfm from "remark-gfm";

import "./App.css";

// Set VITE_API_URL in frontend/.env when deploying.
const API_URL = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

const interestsList = [

"Beaches",

"Mountains",

"Adventure",

"Food",

"Shopping",

"History",

"Nature",

"Nightlife",

];

const transportDetails = {

Bus: { icon: "🚌", label: "Bus", color: "bus" },

Train: { icon: "🚆", label: "Train", color: "train" },

Car: { icon: "🚗", label: "Car", color: "car" },

Flight: { icon: "✈️", label: "Flight", color: "flight" },

};

const agentTabs = [

{

id: "destination_guide",

icon: "⌖",

title: "Destination Guide",

description: "Places and attractions to explore",

},

{

id: "budget_breakdown",

icon: "₹",

title: "Budget Breakdown",

description: "Understand your travel expenses",

},

{

id: "weather_guide",

icon: "☀",

title: "Weather Guide",

description: "Seasonal expectations and useful tips",

},

{

id: "itinerary",

icon: "▦",

title: "Day-by-Day Itinerary",

description: "Your complete daily travel schedule",

},

];

function formatCurrency(value) {

return `₹${Number(value || 0).toLocaleString("en-IN")}`;

}

function getLocalDate() {

const today = new Date();

const year = today.getFullYear();

const month = String(today.getMonth() + 1).padStart(2, "0");

const day = String(today.getDate()).padStart(2, "0");

return `${year}-${month}-${day}`;

}

async function readApiResponse(response) {

const text = await response.text();

let data;

try {

data = text ? JSON.parse(text) : {};

} catch {

throw new Error("The backend returned an invalid response.");

}

if (!response.ok || data.success === false) {
const detail = data.detail ?? data.message;
if (Array.isArray(detail)) {
throw new Error(detail.map((item) => {
const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : "";
return `${field ? `${field}: ` : ""}${item.msg || "Invalid input"}`;
}).join(" | "));
}
if (detail && typeof detail === "object") {
throw new Error(detail.message || detail.msg || "The request could not be completed.");
}
throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status}). Please try again.`);
}

return data;

}

function BudgetAnalytics({ categories, totalBudget, remaining, withinBudget }) {

const total = Math.max(0, Number(totalBudget) || 0);

const safeCategories = (Array.isArray(categories) ? categories : []).map((category) => ({

...category,

value: Math.max(0, Number(category.value) || 0),

}));

const planned = safeCategories.reduce((sum, item) => sum + item.value, 0);

const colors = ["#3978D4", "#22A477", "#E3A33B", "#8A70CC", "#D4779A", "#82909E"];

const circumference = 2 * Math.PI * 64;

const chartSegments = safeCategories.reduce((segments, category) => {
const previousOffset = segments.length ? segments[segments.length - 1].offset + segments[segments.length - 1].length : 0;
const length = total > 0 ? (category.value / total) * circumference : 0;
segments.push({ category, offset: previousOffset, length });
return segments;
}, []);

const overBudget = !withinBudget || planned > total;

const remainingAmount = Math.max(0, total - planned);

const formatPercent = (value) =>

total > 0 ? `${((value / total) * 100).toFixed(1)}%` : "0%";

const plannedPercent = total > 0 ? Math.min((planned / total) * 100, 100) : 0;

return (

<div className="budget-analytics">

<div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: "14px", margin: "18px 0 24px" }}>

<div className="budget-analytics-stat"><small>Total trip budget</small><strong>{formatCurrency(total)}</strong></div>

<div className="budget-analytics-stat"><small>Planned expenses</small><strong>{formatCurrency(planned)}</strong></div>

<div className="budget-analytics-stat">

<small>{overBudget ? "Budget status" : "Unallocated balance"}</small>

<strong style={{ color: overBudget ? "#c45b45" : "#21865f" }}>

{overBudget ? "Over budget" : formatCurrency(remainingAmount)}

</strong>

</div>

</div>

<div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "22px", alignItems: "stretch", margin: "20px 0" }}>

<div style={{ border: "1px solid var(--border-color, #e5e7eb)", borderRadius: "14px", padding: "20px", minWidth: 0 }}>

<h4 style={{ marginTop: 0 }}>Where your money goes</h4>

<div style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: "20px", flexWrap: "wrap" }}>

<div style={{ position: "relative", width: "185px", height: "185px", flex: "0 0 185px" }}>

<svg viewBox="0 0 160 160" width="100%" height="100%" role="img" aria-label="Doughnut chart showing the expense distribution">

<circle cx="80" cy="80" r="64" fill="none" stroke="#e9edf2" strokeWidth="20" />

{chartSegments.map((segment, index) => (

<circle

key={segment.category.label}

cx="80" cy="80" r="64"

fill="none"

stroke={colors[index % colors.length]}

strokeWidth="20"

strokeDasharray={`${segment.length} ${circumference - segment.length}`}

strokeDashoffset={-segment.offset}

transform="rotate(-90 80 80)"

/>

))}

</svg>

<div style={{ position: "absolute", inset: 0, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", textAlign: "center", pointerEvents: "none" }}>

<small style={{ color: "var(--muted, #687385)" }}>Total budget</small>

<strong style={{ fontSize: "18px" }}>{formatCurrency(total)}</strong>

</div>

</div>

<div style={{ display: "grid", gap: "10px", minWidth: "170px" }}>

{safeCategories.map((category, index) => (

<div key={category.label} style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "13px" }}>

<span aria-hidden="true" style={{ width: "10px", height: "10px", borderRadius: "50%", background: colors[index % colors.length], flex: "0 0 10px" }} />

<span style={{ flex: 1 }}>{category.label}</span>

<strong>{formatPercent(category.value)}</strong>

</div>

))}

</div>

</div>

</div>

<div style={{ border: "1px solid var(--border-color, #e5e7eb)", borderRadius: "14px", padding: "20px", minWidth: 0 }}>

<h4 style={{ marginTop: 0 }}>Expense comparison</h4>

<p style={{ fontSize: "13px", color: "var(--muted, #687385)", marginTop: "-6px" }}>

Each bar represents a share of your total trip budget.

</p>

<div style={{ display: "grid", gap: "15px" }}>

{safeCategories.map((category, index) => {

const percent = total > 0 ? (category.value / total) * 100 : 0;

return (

<div key={category.label}>

<div style={{ display: "flex", justifyContent: "space-between", gap: "10px", marginBottom: "6px", fontSize: "13px" }}>

<span>{category.label}</span>

<strong>{formatCurrency(category.value)} ({percent.toFixed(1)}%)</strong>

</div>

<div style={{ height: "9px", background: "#edf0f4", borderRadius: "20px", overflow: "hidden" }}>

<div style={{ width: `${Math.min(percent, 100)}%`, height: "100%", background: colors[index % colors.length], borderRadius: "20px", transition: "width 300ms ease" }} />

</div>

</div>

);

})}

</div>

</div>

</div>

<div style={{ margin: "18px 0", padding: "16px", borderRadius: "12px", background: overBudget ? "#fff2ef" : "#edf8f2", color: overBudget ? "#9d3f32" : "#216b4c" }}>

<strong>{overBudget ? "Budget needs attention" : "Budget analysis"}</strong>

<p style={{ margin: "6px 0 0", fontSize: "14px" }}>

{overBudget

? `Planned expenses are ${formatCurrency(Math.max(0, planned - total))} above your total budget. Review the allocations before travelling.`

: `${formatCurrency(planned)} of ${formatCurrency(total)} is assigned (${plannedPercent.toFixed(1)}%). ${formatCurrency(remainingAmount)} is not yet assigned to a category.`}

</p>

</div>

</div>

);

}

function App() {

const [form, setForm] = useState({

origin: "",

destination: "",

budget: "",

days: "",

startDate: "",

travelers: "",

interests: [],

});

const [transportOptions, setTransportOptions] = useState([]);

const [selectedTransport, setSelectedTransport] = useState(null);

const [transportBudgetGuide, setTransportBudgetGuide] = useState(0);

const [transportBudgetPercentage, setTransportBudgetPercentage] =

useState(50);

const [pricingNote, setPricingNote] = useState("");

const [planResult, setPlanResult] = useState(null);

const [transportLoading, setTransportLoading] = useState(false);

const [planLoading, setPlanLoading] = useState(false);

const [error, setError] = useState("");

const [activeTab, setActiveTab] = useState("destination_guide");

const updateForm = (field, value) => {

setForm((previous) => ({

...previous,

[field]: value,

}));

// Old transport prices and plans must not be reused

// after the user changes trip details.

setTransportOptions([]);

setSelectedTransport(null);

setPlanResult(null);

setError("");

};

const toggleInterest = (interest) => {

setForm((previous) => {

const exists = previous.interests.includes(interest);

return {

...previous,

interests: exists

? previous.interests.filter((item) => item !== interest)

: [...previous.interests, interest],

};

});

setPlanResult(null);

setError("");

};

const validateForm = () => {

if (!form.origin.trim() || !form.destination.trim()) {

setError("Please enter both your starting city and destination.");

return false;

}

if (

!form.budget ||

Number(form.budget) <= 0 ||

!Number.isFinite(Number(form.budget))

) {

setError("Please enter a valid total trip budget.");

return false;

}

if (!form.days || Number(form.days) < 1 || Number(form.days) > 30) {
setError("Please select a trip duration between 1 and 30 days.");
return false;
}
if (!form.travelers || Number(form.travelers) < 1 || Number(form.travelers) > 50) {
setError("Please select the number of travelers.");
return false;
}
if (!form.startDate) {

setError("Please select your travel start date.");

return false;

}

if (form.startDate < getLocalDate()) {

setError("Please select today or a future travel date.");

return false;

}

if (

form.origin.trim().toLowerCase() ===

form.destination.trim().toLowerCase()

) {

setError("Starting city and destination cannot be the same.");

return false;

}

return true;

};

const handleFindTransportation = async (event) => {

event.preventDefault();

if (!validateForm()) return;

setError("");

setPlanResult(null);

setTransportOptions([]);

setSelectedTransport(null);

setTransportLoading(true);

try {

const response = await fetch(

`${API_URL}/api/trips/transport-options`,

{

method: "POST",

headers: {

"Content-Type": "application/json",

},

body: JSON.stringify({

origin: form.origin.trim(),

destination: form.destination.trim(),

travelers: Number(form.travelers),

startDate: form.startDate,

budget: Number(form.budget),

}),

}

);

const data = await readApiResponse(response);

const options = Array.isArray(data.options) ? data.options : [];
setTransportOptions(options);

setTransportBudgetGuide(Number(data.transport_budget_guide) || 0);

setTransportBudgetPercentage(

Number(data.transport_budget_percentage) || 50

);

setPricingNote(data.pricing_note || "");

if (options.length === 0) {
setError("No transportation estimates were returned. Please check the route details and try again.");
} else {

const preferred = options.find(

(option) => option.fits_total_trip_budget === true

);

const cheapest = [...options].sort(

(a, b) => Number(a.estimated_cost) - Number(b.estimated_cost)

)[0];

setSelectedTransport(preferred || cheapest || null);

}

} catch (err) {

setError(

err.message ||

"Unable to connect to the backend. Make sure FastAPI is running."

);

} finally {

setTransportLoading(false);

}

};

const handleGeneratePlan = async () => {

if (!selectedTransport) {
setError("Please select a transportation option first.");
return;
}
if (
!selectedTransport.mode ||
!Number.isFinite(Number(selectedTransport.estimated_cost)) ||
!Number.isFinite(Number(selectedTransport.one_way_hours)) ||
Number(selectedTransport.one_way_hours) <= 0
) {
setError("The selected transport option is incomplete. Please find and select transportation again.");
return;
}
if (!validateForm()) return;

setError("");

setPlanLoading(true);

setPlanResult(null);

try {

const response = await fetch(`${API_URL}/api/trips/plan`, {

method: "POST",

headers: {

"Content-Type": "application/json",

},

body: JSON.stringify({

origin: form.origin.trim(),

destination: form.destination.trim(),

budget: Number(form.budget),

days: Number(form.days),

startDate: form.startDate,

travelers: Number(form.travelers),

interests: form.interests,

transportMode: selectedTransport.mode,

transportCost: Number(selectedTransport.estimated_cost),

oneWayTravelHours: Number(selectedTransport.one_way_hours),

}),

});

const data = await readApiResponse(response);

setPlanResult(data);

setActiveTab("destination_guide");

setTimeout(() => {

document

.getElementById("trip-results")

?.scrollIntoView({ behavior: "smooth" });

}, 100);

} catch (err) {

setError(

err.message ||

"Unable to generate your trip. Please check the backend."

);

} finally {

setPlanLoading(false);

}

};

const activeAgentContent =

planResult?.agents?.[activeTab] || "No information available.";

const budget = planResult?.budget_summary;

const budgetCategories = budget

? [

{ label: "Transportation", value: Number(budget.transport) || 0 },

{ label: "Accommodation", value: Number(budget.accommodation) || 0 },

{ label: "Food", value: Number(budget.food) || 0 },

{ label: "Local transport", value: Number(budget.local_transport) || 0 },

{ label: "Activities", value: Number(budget.activities) || 0 },

{ label: "Emergency reserve", value: Number(budget.emergency) || 0 },

]

: [];

return (

<div className="app">

<nav className="navbar">

<div className="logo">

<span>✈️</span>

<span>TravelMate</span>

</div>

<div className="nav-links">

<a href="#home">Home</a>

<a href="#planner">Plan Trip</a>

<a href="#agents">AI Agents</a>

</div>

<a href="#planner" className="nav-button">

Start Planning

</a>

</nav>

<section className="hero" id="home">

<div className="hero-content">

<span className="hero-label">

YOUR AI-POWERED TRAVEL COMPANION

</span>

<h1>

Explore the world.

<br />

<span>We'll plan the journey.</span>

</h1>

<p>

Create personalized travel plans with intelligent AI agents,

practical budgets, transportation estimates, and day-by-day

recommendations.

</p>

<a href="#planner" className="submit-button">

Plan My Journey →

</a>

</div>

<div className="hero-image" aria-label="Travel destination">

<div className="hero-image-content">

<span>🌍</span>

<strong>Your next adventure starts here</strong>

</div>

</div>

</section>

<section className="agents-section" id="agents">

<div className="section-heading">

<span className="hero-label">

INTELLIGENT TRAVEL PLANNING

</span>

<h2>Meet your AI travel team</h2>

<p>

Four specialized AI agents work together to create your travel

plan.

</p>

</div>

<div className="agent-grid">

<div className="agent-card">

<span>⌖</span>

<h3>Destination Researcher</h3>

<p>Finds attractions, experiences, local food, and travel tips.</p>

</div>

<div className="agent-card">

<span>₹</span>

<h3>Budget Planner</h3>

<p>Calculates expense allocations and helps control spending.</p>

</div>

<div className="agent-card">

<span>☀</span>

<h3>Weather Guide</h3>

<p>Provides seasonal guidance and practical packing suggestions.</p>

</div>

<div className="agent-card">

<span>▦</span>

<h3>Itinerary Planner</h3>

<p>Creates a practical day-by-day travel schedule.</p>

</div>

</div>

</section>

<section className="planner-section" id="planner">

<div className="section-heading">

<span className="hero-label">LET'S BUILD YOUR JOURNEY</span>

<h2>Plan your complete trip</h2>

<p>

First enter your trip details. Then choose how you want to travel.

</p>

</div>

<div className="planner-card">

<div className="step-heading">

<span className="step-number">01</span>

<div>

<h3>Your journey details</h3>

<p>Where are you starting from and where are you going?</p>

</div>

</div>

<form onSubmit={handleFindTransportation}>

<div className="form-grid">

<div className="form-group">

<label htmlFor="origin">FROM CITY</label>

<input

id="origin"

type="text"

placeholder="e.g. Nagpur"

value={form.origin}

onChange={(e) => updateForm("origin", e.target.value)}

required

/>

</div>

<div className="form-group">

<label htmlFor="destination">DESTINATION</label>

<input

id="destination"

type="text"

placeholder="e.g. Goa"

value={form.destination}

onChange={(e) =>

updateForm("destination", e.target.value)

}

required

/>

</div>

<div className="form-group">

<label htmlFor="budget">TOTAL BUDGET (₹)</label>

<input

id="budget"

type="number"

min="1"

max="10000000"

step="1"

placeholder="Enter your total budget"

value={form.budget}

onChange={(e) => updateForm("budget", e.target.value)}

required

/>

</div>

<div className="form-group">

<label htmlFor="days">TOTAL TRIP DURATION</label>

<select

id="days"

value={form.days}

onChange={(e) => updateForm("days", e.target.value)}

required

>

<option value="" disabled>Select days</option>

{Array.from({ length: 30 }, (_, index) => index + 1).map((day) => (

<option key={day} value={day}>

{day} {day === 1 ? "Day" : "Days"}

</option>

))}

</select>

<small className="field-hint">Includes outbound travel, sightseeing, and return travel. The planner calculates how many full sightseeing days fit.</small>

</div>

<div className="form-group">

<label htmlFor="startDate">START DATE</label>

<input

id="startDate"

type="date"

min={getLocalDate()}

value={form.startDate}

onChange={(e) => updateForm("startDate", e.target.value)}

required

/>

</div>

<div className="form-group">

<label htmlFor="travelers">TRAVELERS</label>

<select

id="travelers"

value={form.travelers}

onChange={(e) => updateForm("travelers", e.target.value)}

required

>

<option value="" disabled>Select travelers</option>

{Array.from({ length: 10 }, (_, index) => index + 1).map(

(number) => (

<option key={number} value={number}>

{number} {number === 1 ? "Traveler" : "Travelers"}

</option>

)

)}

</select>

</div>

</div>

<div className="form-group interests-group">

<label>WHAT DO YOU LOVE?</label>

<div className="interest-list">

{interestsList.map((interest) => (

<button

type="button"

key={interest}

className={`interest-chip ${

form.interests.includes(interest) ? "active" : ""

}`}

onClick={() => toggleInterest(interest)}

>

{form.interests.includes(interest) ? "✓ " : "+ "}

{interest}

</button>

))}

</div>

</div>

<button

type="submit"

className="submit-button"

disabled={transportLoading || planLoading}

>

{transportLoading

? "Finding transportation..."

: "Find Transportation Options →"}

</button>

</form>

{error && (

<div className="error-message" role="alert">

⚠️ {error}

</div>

)}

{transportOptions.length > 0 && (

<section className="transport-section">

<div className="step-heading">

<span className="step-number">02</span>

<div>

<h3>Choose your transportation</h3>

<p>

Select how you want to travel from{" "}

<strong>{form.origin}</strong> to{" "}

<strong>{form.destination}</strong>.

</p>

</div>

</div>

<div className="route-summary">

<div>

<small>FROM</small>

<strong>{form.origin}</strong>

</div>

<span>→</span>

<div>

<small>TO</small>

<strong>{form.destination}</strong>

</div>

</div>

<div className="transport-budget-guide">

<strong>Your transportation budget guide</strong>

<p>

Total trip budget:{" "}

<strong>{formatCurrency(form.budget)}</strong>.

Suggested round-trip transport allowance:{" "}

<strong>{formatCurrency(transportBudgetGuide)}</strong>{" "}

({transportBudgetPercentage}% of your total budget).

</p>

<small>

This is a planning guide, not a guaranteed fare limit.

</small>

</div>

<div className="transport-grid">

{transportOptions.map((option) => {

const details = transportDetails[option.mode];

const selected =

selectedTransport?.mode === option.mode;

return (

<button

type="button"

key={option.mode}

className={`transport-card ${

selected ? "selected" : ""

}`}

onClick={() => {

setSelectedTransport(option);

setPlanResult(null);

setError("");

}}

>

<div className="transport-card-top">

<span className="transport-icon">

{details?.icon || "🚍"}

</span>

{selected && (

<span className="selected-label">✓ Selected</span>

)}

</div>

<h3>{option.mode}</h3>

<p>{option.description}</p>

<small>ESTIMATED ROUND-TRIP COST</small>

<strong className="transport-price">

{formatCurrency(option.estimated_cost)}

</strong>

<small>

For {form.travelers}{" "}

{Number(form.travelers) === 1

? "traveler"

: "travelers"}

</small>

<div className="budget-status">

{option.fits_total_trip_budget === false

? "⚠ Exceeds your complete trip budget"

: option.within_transport_budget

? "✓ Within suggested transport budget"

: "⚠ Fits total budget, but exceeds transport guide"}

</div>

<small>{option.budget_message}</small>

<small>{option.fare_basis}</small>

<div className="travel-time">

◷ ONE-WAY TRAVEL TIME{" "}

<strong>{option.one_way_hours} hours</strong>

</div>

<p>

<strong>Advantage:</strong> {option.advantage}

</p>

<p>

<strong>Consider:</strong> {option.consideration}

</p>

<span className="choose-label">

{selected ? "Selected ✓" : "Choose this option"}

</span>

</button>

);

})}

</div>

<p className="pricing-note">

ⓘ{" "}

{pricingNote ||

"Costs are approximate round-trip estimates, not confirmed live fares."}

</p>

{selectedTransport && (

<div className="selected-transport-summary">

<h3>YOUR SELECTED TRANSPORT</h3>

<p>

{transportDetails[selectedTransport.mode]?.icon}{" "}

<strong>{selectedTransport.mode}</strong>

</p>

<p>

ROUND-TRIP COST:{" "}

<strong>

{formatCurrency(selectedTransport.estimated_cost)}

</strong>

</p>

{selectedTransport.mode !== "Car" && (

<p>

PER PERSON: <strong>{formatCurrency(Number(selectedTransport.estimated_cost) / Math.max(1, Number(form.travelers)))}</strong>

</p>

)}

<p>

ONE-WAY TIME:{" "}

<strong>

{selectedTransport.one_way_hours} hours

</strong>

</p>

</div>

)}

<button

type="button"

className="submit-button"

onClick={handleGeneratePlan}

disabled={planLoading || !selectedTransport}

>

{planLoading

? "Your AI travel team is planning..."

: "Generate My Complete Trip →"}

</button>

</section>

)}

</div>

</section>

{planResult && (

<section className="results-section" id="trip-results">

<div className="section-heading">

<span className="hero-label">YOUR PERSONALIZED TRIP</span>

<h2>

Your {planResult.trip.destination} adventure is ready!

</h2>

<p>

Your complete journey from {planResult.trip.origin} to{" "}

{planResult.trip.destination} has been planned.

</p>

</div>

<div className="trip-summary-grid">

<div>

<small>FROM CITY</small>

<strong>{planResult.trip.origin}</strong>

</div>

<div>

<small>DESTINATION</small>

<strong>{planResult.trip.destination}</strong>

</div>

<div>

<small>TOTAL BUDGET</small>

<strong>{formatCurrency(planResult.trip.budget)}</strong>

</div>

<div>

<small>DURATION</small>

<strong>{planResult.trip.days} Days</strong>

</div>

<div>

<small>TRAVELERS</small>

<strong>{planResult.trip.travelers}</strong>

</div>

<div>

<small>START DATE</small>

<strong>{planResult.trip.startDate}</strong>

</div>

<div>

<small>TRANSPORT</small>

<strong>{planResult.trip.transportMode}</strong>

</div>

<div>

<small>ROUND-TRIP COST</small>

<strong>

{formatCurrency(planResult.trip.transportCost)}

</strong>

</div>

</div>

<div
className={`trip-ai-status ${planResult.ai_status === "partial" ? "partial" : "success"}`}
role="status"
style={{ padding: "16px 18px", margin: "18px 0", borderRadius: "12px", border: "1px solid var(--border-color, #e5e7eb)" }}
>
<strong>{planResult.ai_status === "partial" ? "Plan generated with some AI fallbacks" : "Travel plan generated"}</strong>
<p>{planResult.ai_status === "partial"
? "One or more AI agents could not complete their task. Available sections and fallback guidance are shown below."
: "Your travel plan and budget estimates are ready. Review the travel feasibility notes before booking."}</p>
</div>

{planResult.travel_analysis && (
<div className="trip-feasibility" style={{ padding: "18px", margin: "18px 0", border: "1px solid var(--border-color, #e5e7eb)", borderRadius: "14px" }}>
<h3>Travel duration and feasibility</h3>
<div className="trip-summary-grid">
<div><small>TRAVEL STATUS</small><strong>
{planResult.travel_analysis.trip_status === "travel_and_sightseeing_fit"
? "Travel and sightseeing fit"
: planResult.travel_analysis.trip_status === "travel_fits_but_no_full_sightseeing_day"
? "No full sightseeing day" : "Trip duration is too short"}
</strong></div>
<div><small>FULL SIGHTSEEING DAYS</small><strong>{Number(planResult.travel_analysis.full_sightseeing_days) || 0}</strong></div>
<div><small>TRAVEL DAYS PER LEG</small><strong>{Number(planResult.travel_analysis.travel_days_per_leg) || 0}</strong></div>
<div><small>SUGGESTED MINIMUM DURATION</small><strong>{Number(planResult.travel_analysis.recommended_minimum_days) || 0} days</strong></div>
</div>
</div>
)}

{Array.isArray(planResult.ai_errors) && planResult.ai_errors.length > 0 && (
<div className="trip-warnings">
<h3>AI agent notices</h3>
<ul>{planResult.ai_errors.map((item, index) => <li key={`ai-error-${index}`}>{item}</li>)}</ul>
</div>
)}

{planResult.travel_analysis?.warnings?.length > 0 && (

<div className="trip-warnings">

<h3>⚠️ Important trip considerations</h3>

<ul>

{planResult.travel_analysis.warnings.map(

(warning, index) => (

<li key={index}>{warning}</li>

)

)}

</ul>

</div>

)}

{budget && (

<div className="budget-overview">

<h3>Your complete budget at a glance</h3>

<BudgetAnalytics

categories={budgetCategories}

totalBudget={budget.total_budget}

remaining={budget.remaining}

withinBudget={budget.within_budget}

/>

<p className="pricing-note">The transport amount and all other categories are already included in the total budget. The unallocated balance is what remains after every planned category is counted.</p>

{budget.destination_nights !== undefined && (
<div className="budget-night-summary" style={{ padding: "14px", margin: "14px 0", borderRadius: "10px", background: "var(--surface-muted, #f5f7fa)" }}>
<p><strong>Estimated destination stay:</strong> {Number(budget.destination_nights) || 0} night(s)</p>
<p><strong>Accommodation allowance per night:</strong> {formatCurrency(budget.accommodation_budget_per_destination_night)}</p>
<small>These are planning allocations, not confirmed hotel rates or room availability.</small>
</div>
)}

<h4>Expense allocation</h4>

<div className="budget-overview-grid">

{budgetCategories.map((category) => (

<div key={category.label}>

<small>{category.label}</small>

<strong>{formatCurrency(category.value)}</strong>

</div>

))}

</div>

<p>

Planned expenses:{" "}

<strong>

{formatCurrency(

budget.transport +

budget.accommodation +

budget.food +

budget.local_transport +

budget.activities +

budget.emergency

)}

</strong>

{" / "}

<strong>{formatCurrency(budget.total_budget)}</strong>

</p>

{!budget.within_budget && (

<p className="error-message">

Your selected transport alone exceeds the total budget.

Choose another option or increase your budget.

</p>

)}

</div>

)}
<div className="section-heading">

<span className="hero-label">YOUR AI TRAVEL TEAM</span>

<h2>Explore your travel plan</h2>

<p>Select a section below to see its recommendations.</p>

</div>

<div className="agent-tabs">

{agentTabs.map((tab) => (

<button

type="button"

key={tab.id}

className={`agent-tab ${

activeTab === tab.id ? "active" : ""

}`}

onClick={() => setActiveTab(tab.id)}

>

<span>{tab.icon}</span>

<strong>{tab.title}</strong>

<small>{tab.description}</small>

<span>→</span>

</button>

))}

</div>

<div className="agent-result-card">

<div className="agent-result-heading">

<span>

AI AGENT{" "}

{String(

agentTabs.findIndex((tab) => tab.id === activeTab) + 1

).padStart(2, "0")}

</span>

<h2>

{agentTabs.find((tab) => tab.id === activeTab)?.title}

</h2>

</div>

<div className="markdown-content">

<ReactMarkdown remarkPlugins={[remarkGfm]}>

{activeAgentContent}

</ReactMarkdown>

</div>

</div>

<div className="trip-disclaimer">

<strong>Before you travel</strong>

<p>{planResult.disclaimer || planResult.notice || "Prices and availability are estimates. Confirm details with providers before booking."}</p>

</div>

</section>

)}

<section className="about-section">

<div className="section-heading">

<span className="hero-label">ABOUT TRAVELMATE</span>

<h2>Smarter planning. Better journeys.</h2>

<p>

TravelMate combines multiple AI agents to help organize your

destination research, budget, seasonal guidance, and itinerary.

</p>

</div>

</section>

<footer className="footer">

<div className="logo">✈️ TravelMate</div>

<p>Plan smarter. Travel happier.</p>

</footer>

</div>

);

}

export default App;
