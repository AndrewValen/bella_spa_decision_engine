# Bella Spa Decision Engine

A small, vertical “decision engine” prototype for a nail/spa business.

Instead of dumping charts, this script ingests point-of-sale and staffing data
and outputs a **weekly decision brief**:

- Which hours are **low-margin / unprofitable** (revenue vs. labor).
- Which **regular customers** look overdue vs. their usual visit pattern.
- Which **services** are strong enough to test a small price increase on.
- A short, human-readable summary you could email to an owner.

> This is a prototype of a vertical “Insight Box” / Decisions-as-a-Service product.

---

## How it works

`decision_engine.py`:

1. Loads CSV exports from a `data/` folder:
   - `appointments.csv`
   - `staff_shifts.csv`
   - `customers.csv` (optional but recommended)
   - `services.csv`

2. Computes:
   - **Hourly revenue** from completed appointments.
   - **Hourly labor cost** from staff shifts.
   - **Profit per hour** for each day/time slot.
   - **Visit patterns** and **median intervals** for returning customers.
   - **Service performance** (volume, revenue share, avg ticket).

3. Generates a **“Weekly Decision Brief”** in the terminal, including:
   - Top 3 recommendations (staffing, retention, pricing).
   - Worst 5 low-margin hours + estimated annual loss.
   - At-risk regular customers + estimated 90-day value at risk.
   - Strong services flagged as price-test candidates.
   - A data summary for context.

4. Writes a machine-readable `recommendations.json` file that a future UI or email job can consume.

---

## Setup

```bash
# Clone the repo
git clone https://github.com/AndrewValen/bella_spa_decision_engine.git
cd bella_spa_decision_engine

# Create & activate virtual environment (Python 3.10+ recommended)
python -m venv .venv
source .venv/bin/activate   # on macOS/Linux
# .venv\Scripts\activate    # on Windows

# Install dependencies
pip install -r requirements.txt
