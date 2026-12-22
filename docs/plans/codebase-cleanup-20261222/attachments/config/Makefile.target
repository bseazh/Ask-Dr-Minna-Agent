.PHONY: proto setup setup-agent test test-py test-go build build-go frontend-build server frontend lint clean

# Locate Go 1.25: system package, user SDK install, or PATH fallback
GO ?= $(shell \
  if [ -x /usr/lib/go-1.25/bin/go ]; then echo /usr/lib/go-1.25/bin/go; \
  elif [ -x $(HOME)/sdk/go1.25.9/bin/go ]; then echo $(HOME)/sdk/go1.25.9/bin/go; \
  else echo go; fi)

# Locate Node 22+ via nvm or PATH fallback
NVM_NODE      := $(HOME)/.nvm/versions/node
NODE_BIN      ?= $(shell \
  found=$$(ls -d $(NVM_NODE)/v22.*/bin/node 2>/dev/null | sort -V | tail -1); \
  if [ -x "$$found" ]; then dirname "$$found"; \
  else echo ""; fi)

FRONTEND_DOMAIN ?= www.cyberverse.cc
FRONTEND_WS_BASE ?= wss://$(FRONTEND_DOMAIN)

# Proto generation (Python + Go)
proto:
	./scripts/generate_proto.sh

# First-time setup (install Python deps before proto so grpc_tools is available)
setup:
	pip install -e ".[dev,inference]"
	$(MAKE) proto
	cd frontend && npm install

setup-agent:
	pip install -e ".[agent]"

# Testing
test: test-py test-go

test-py:
	python -m pytest tests/unit -v

test-go:
	cd server && $(GO) test ./... -v

# Development servers
#   The project stack is started by scripts/minna_run.py instead; these targets
#   are the upstream single-service entry points.
server:
	# Load env files and start livekit-enabled server.
	@set -a; [ -f ./.env ] && . ./.env; [ -f ./config/env ] && . ./config/env; set +a; \
	  cd server && $(GO) run -tags livekit ./cmd/cyberverse-server/ --config ../config/cyberverse.yaml

frontend:
	@if [ -n "$(NODE_BIN)" ]; then export PATH=$(NODE_BIN):$$PATH; fi; cd frontend && CHOKIDAR_USEPOLLING=true npm run dev

# Build
build: build-go frontend-build

build-go:
	# Build with the "livekit" tag so LiveKit functionality is enabled in production too.
	# Pure Go since the 2026-12 cleanup: no opus/soxr C libraries are needed.
	cd server && $(GO) build -tags livekit -o ../bin/cyberverse-server ./cmd/cyberverse-server/

frontend-build:
	@if [ -n "$(NODE_BIN)" ]; then export PATH=$(NODE_BIN):$$PATH; fi; cd frontend && VITE_WS_BASE=$(FRONTEND_WS_BASE) npm run build

# Clean generated files
clean:
	rm -f inference/generated/*_pb2*.py
	rm -f server/internal/pb/*.go
	rm -rf bin/
