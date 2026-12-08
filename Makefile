.PHONY: setup pilot benchmark report test

setup:
	bash scripts/setup.sh
	bash scripts/models.sh

pilot:
	python3 scripts/benchmark.py --pilot

benchmark:
	python3 scripts/benchmark.py

report:
	python3 scripts/report.py

test:
	python3 -m unittest discover -s scripts
