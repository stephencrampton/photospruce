.DEFAULT_GOAL := help

UV ?= $(or $(shell command -v uv 2>/dev/null),$(wildcard /opt/homebrew/bin/uv),$(HOME)/.local/bin/uv)
export INPUT

BUILD_NUMBER ?= $(shell awk '/^CURRENT_PROJECT_VERSION / {print $$3}' ios/PhotoSpruce.xcconfig)
ARCHIVE = build/PhotoSpruce-$(BUILD_NUMBER).xcarchive

.PHONY: help bootstrap install demo auto test check format clean mac ios ios-run ios-archive test-mobile test-album build-simulator

help:
	@echo "  make demo                  Set up Python and enhance the birthday photo"
	@echo "  make auto INPUT='My Photos'  Enhance one file or a folder, including subfolders"
	@echo "  make install               Set up uv, Python and locked dependencies"
	@echo "  make mac                   Build and verify dist/PhotoSpruce.dmg"
	@echo "  make ios                   Build for iPhone and iPad without signing"
	@echo "  make ios-run               Build, sign, install and launch on a USB device"
	@echo "  make ios-archive           Sign and verify a local archive (BUILD_NUMBER=N)"
	@echo "  make test-mobile           Compare iPhone and iPad simulator exports with Mac"
	@echo "  make test-album            Test album saves in a disposable simulator"
	@echo "  make test / check / format Run tests, run all checks or apply Ruff fixes"
	@echo "  make clean                 Delete build outputs, archives and caches"

bootstrap:
	@if ! test -x "$(UV)"; then \
		if command -v brew >/dev/null 2>&1; then \
			brew install uv; \
		else \
			installer=$$(curl -fsSL https://astral.sh/uv/install.sh) && sh -c "$$installer"; \
		fi; \
	fi

demo: install
	"$(UV)" run --locked spruce auto docs/benchmarks/fixtures/birthday-cast.jpg

auto: install
	@test -n "$$INPUT" || { echo "Usage: make auto INPUT='photo or folder'"; exit 2; }
	"$(UV)" run --locked spruce auto -- "$$INPUT"

mac: bootstrap
	UV_BIN="$(UV)" "$(UV)" run --no-project --managed-python --python 3.12 python macos/build.py

ios:
	xcodebuild -project ios/PhotoSpruce.xcodeproj -scheme PhotoSpruce -configuration Release -destination 'generic/platform=iOS' -derivedDataPath build/ios-unsigned CODE_SIGNING_ALLOWED=NO build

ios-run:
	/usr/bin/python3 ios/run.py

ios-archive:
	xcodebuild -project ios/PhotoSpruce.xcodeproj -scheme PhotoSpruce -configuration Release \
		-destination 'generic/platform=iOS' -archivePath "$(ARCHIVE)" \
		CURRENT_PROJECT_VERSION="$(BUILD_NUMBER)" archive
	/usr/bin/python3 ios/verify.py "$(ARCHIVE)"

build-simulator:
	xcodebuild -project ios/PhotoSpruce.xcodeproj -scheme PhotoSpruce -configuration Debug \
		-destination 'generic/platform=iOS Simulator' ARCHS="$$(uname -m)" \
		SWIFT_ACTIVE_COMPILATION_CONDITIONS=PHOTOSPRUCE_SMOKE \
		PRODUCT_BUNDLE_IDENTIFIER=com.stephencrampton.PhotoSpruce.parity \
		-derivedDataPath build/sim build

test-mobile: install build-simulator
	"$(UV)" run --locked python -m ios.Tests.parity

test-album: install build-simulator
	"$(UV)" run --locked python -m ios.Tests.album

install: bootstrap
	@"$(UV)" sync --locked --inexact
	@# iCloud can mark .pth files hidden. Python then skips editable installs.
	@if test "$$(uname)" = Darwin && test -n "$(findstring com~apple~CloudDocs,$(CURDIR))"; then \
		site="$$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"; \
		if test -f "$$site/_editable_impl_photospruce.pth" && ! test -e "$$site/photospruce"; then \
			ln -s "$(CURDIR)/photospruce" "$$site/photospruce"; \
		fi; \
	fi
	@.venv/bin/spruce --help >/dev/null

test: install
	"$(UV)" run --locked python -m unittest discover -s tests -v

check: test
	"$(UV)" run --locked ruff check .
	"$(UV)" run --locked ruff format --check .

format: bootstrap
	"$(UV)" run ruff check --fix .
	"$(UV)" run ruff format .

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache
	rm -rf build dist .coverage htmlcov
	find photospruce tests -type d -name __pycache__ -prune -exec rm -rf {} +
	find photospruce tests -type f -name '*.pyc' -delete
