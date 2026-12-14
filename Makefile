PYTHON ?= /usr/bin/python3
UUID = kone-xp-air-battery@local

.PHONY: test package install shell-test

test:
	$(PYTHON) -m unittest discover -s tests -v
	node --input-type=module --check < extension/extension.js

package:
	mkdir -p dist
	gnome-extensions pack --force --out-dir=dist --extra-source=kone_battery.py extension

install: package
	gnome-extensions install --force dist/$(UUID).shell-extension.zip

shell-test: package
	$(PYTHON) tests/run-shell-test.py
