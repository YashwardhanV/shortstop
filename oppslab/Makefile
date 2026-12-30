.PHONY: check db lint types test migrate data disputes baseline

# Everything CI runs, in one command. Needs Docker and uv.
check: db lint types test

db:
	docker compose up -d --wait

lint:
	uv run ruff check .
	uv run ruff format --check .

types:
	uv run mypy

test:
	uv run pytest -q

migrate: db
	uv run alembic upgrade head

# Load the 100 invented disputes and their hidden answers.
data: migrate
	uv run oppslab-testdata

# Read the disputes in your Razorpay test account. Needs a test key.
disputes: migrate
	uv run oppslab-disputes

# Score the rules on the practice cases. Needs `make data` once first.
baseline: migrate
	uv run oppslab-baseline
