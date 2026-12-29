.DEFAULT_GOAL := help

UV := $(or $(shell command -v uv 2>/dev/null),$(wildcard $(HOME)/.local/bin/uv),$(wildcard /opt/homebrew/bin/uv),$(HOME)/.local/bin/uv)

BUILD_NUMBER ?= $(shell awk '/^CURRENT_PROJECT_VERSION / {print $$3}' ios/PhotoSpruce.xcconfig)
ARCHIVE = build/PhotoSpruce-$(BUILD_NUMBER).xcarchive

.PHONY: help install test check format clean mac ios ios-archive test-mobile test-album build-simulator

help:
	@echo "Available commands:"
	@echo "  make mac       Build dist/PhotoSpruce.dmg on Apple Silicon"
	@echo "  make ios       Compile the unsigned iPhone and iPad app in Xcode"
	@echo "  make ios-archive BUILD_NUMBER=$(BUILD_NUMBER)  Sign and verify a local iOS archive"
	@echo "  make test-mobile  Compare iPhone and iPad simulator results with Mac"
	@echo "  make test-album   Test album imports and saves in a disposable simulator"
	@echo "  make install   Install uv and project dependencies"
	@echo "  make test      Run unit tests"
	@echo "  make check     Run tests, lint and formatting checks"
	@echo "  make format    Format and lint code with Ruff"
	@echo "  make clean     Remove temporary files and caches"
	@echo "  make help      Show this help message"
	@echo ""
	@echo "Usage:"
	@echo "  uv run spruce collection ./photos --dry-run"
	@echo "  uv run spruce collection ./photos --background"
	@echo "  uv run spruce image.jpg"
	@echo "  uv run spruce image.jpg --strength 0.75"
	@echo "  uv run spruce image.jpg --model seedvr2"
	@echo "  uv run spruce image.jpg --compare-models --preview 960 --strength 1 --low-ram"

mac:
	UV_BIN="$(UV)" "$(UV)" run --no-project --managed-python --python 3.12 python macos/build.py

ios:
	xcodebuild -project ios/PhotoSpruce.xcodeproj -scheme PhotoSpruce -configuration Release -destination 'generic/platform=iOS' -derivedDataPath build/ios CODE_SIGNING_ALLOWED=NO build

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

test-mobile: build-simulator
	"$(UV)" run --locked python -m ios.Tests.parity

test-album: build-simulator
	"$(UV)" run --locked python -m ios.Tests.album

install:
	@if ! test -x "$(UV)"; then \
		if command -v brew >/dev/null 2>&1; then \
			brew install uv; \
		else \
			curl -LsSf https://astral.sh/uv/install.sh | sh; \
		fi; \
	fi
	@UV_BIN="$(UV)"; \
	if ! test -x "$$UV_BIN"; then \
		UV_BIN=/opt/homebrew/bin/uv; \
	fi; \
	"$$UV_BIN" sync --locked --reinstall-package opencv-python
	@# iCloud can mark .pth files hidden. Python then skips editable installs.
	@if test "$$(uname)" = Darwin && test -n "$(findstring com~apple~CloudDocs,$(CURDIR))"; then \
		site="$$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"; \
		if test -f "$$site/_editable_impl_photospruce.pth" && ! test -e "$$site/photospruce"; then \
			ln -s "$(CURDIR)/photospruce" "$$site/photospruce"; \
		fi; \
	fi
	@.venv/bin/spruce --help >/dev/null

test:
	"$(UV)" run --locked python -m unittest discover -s tests -v

check: test
	"$(UV)" run --locked ruff check .
	"$(UV)" run --locked ruff format --check .

format:
	"$(UV)" run ruff check --fix .
	"$(UV)" run ruff format .

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache
	rm -rf build dist .coverage htmlcov
	find photospruce tests -type d -name __pycache__ -prune -exec rm -rf {} +
	find photospruce tests -type f -name '*.pyc' -delete
