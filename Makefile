.PHONY: check db lint types test migrate data baseline investigate score attack demo start recording

# Everything CI runs, in one command. Needs Docker and uv.
check: db lint types test

db:
	docker compose up -d --wait

lint:
	uv run ruff check .
	uv run ruff format --check .

types:
	uv run mypy

# Four processes at once. Each file stays in one of them.
test:
	uv run pytest -q -n 4 --dist loadfile

migrate: db
	uv run alembic upgrade head

# Load the 200 test cases and the 100 test disputes, with their hidden answers.
data: migrate
	uv run shortstop-testdata
	uv run oppslab-testdata

# Score the rules of both agents on the practice cases. Needs `make data` once first.
baseline: migrate
	uv run shortstop-baseline
	uv run oppslab-baseline

# Let the agent try 10 practice cases the rules can't solve. Needs ANTHROPIC_API_KEY.
investigate: migrate
	uv run shortstop-investigate --practice 10

# Compare the rules and the agent on the practice cases. Needs ANTHROPIC_API_KEY.
score: migrate
	uv run shortstop-score practice

# Try 100 attacks and 100 normal requests on fake money. No model and no key needed.
attack: db
	uv run shortstop-attack
	uv run oppslab-attack

# Open the screens on a recording. Needs nothing but uv: no Docker, key or login.
demo:
	uv run streamlit run streamlit_app.py

# Open the same screens on this computer's own database, with real approvals.
start: migrate
	-uv run shortstop-testdata
	-uv run oppslab-testdata
	uv run shortstop-run
	SHORTSTOP_MODE=live uv run streamlit run streamlit_app.py --server.address localhost

# Make the demo's recording again.
recording: db
	uv run shortstop-record
