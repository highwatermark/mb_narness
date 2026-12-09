.PHONY: test export mock-smoke calibrate-mock smoke standard deep

PYTHONPATH := src

test:
	PYTHONPATH=$(PYTHONPATH) pytest -v

export:
	PYTHONPATH=$(PYTHONPATH) python3 -m md_harness export

mock-smoke:
	PYTHONPATH=$(PYTHONPATH) python3 -m md_harness run --tier smoke --mock

calibrate-mock:
	PYTHONPATH=$(PYTHONPATH) python3 -m md_harness calibrate --judge mock/mock-judge --out reports/mock_validation/calibration_mock.md

smoke:
	PYTHONPATH=$(PYTHONPATH) python3 -m md_harness run --tier smoke

standard:
	PYTHONPATH=$(PYTHONPATH) python3 -m md_harness run --tier standard

deep:
	PYTHONPATH=$(PYTHONPATH) python3 -m md_harness run --tier deep
