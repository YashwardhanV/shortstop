.PHONY: check db lint types test migrate data disputes baseline review score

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

# Let the agent advise on 5 practice disputes. Needs ANTHROPIC_API_KEY.
review: migrate
	uv run oppslab-review --practice 5

# Compare the rules and the agent on the practice cases. Needs ANTHROPIC_API_KEY.
score: migrate
	uv run oppslab-score practice
