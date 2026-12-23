# ResQAnBeeX Local Development Environment Initializer
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  ResQAnBeeX (SC&C) Development Environment Bootstrap" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# Check for Docker
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Warning "Docker is not detected in PATH. Please install or start Docker Desktop."
} else {
    Write-Host "[1/3] Starting Docker backing services (PostgreSQL, TimescaleDB, NATS, Redis, MinIO)..." -ForegroundColor Green
    docker compose -f infrastructure/docker/docker-compose.dev.yml up -d
}

Write-Host "[2/3] Checking Node.js and pnpm..." -ForegroundColor Green
if (Get-Command pnpm -ErrorAction SilentlyContinue) {
    Write-Host "pnpm detected. Installing dependencies..." -ForegroundColor Green
    pnpm install
} else {
    Write-Warning "pnpm is not installed globally. Run 'npm install -g pnpm' to manage workspace packages."
}

Write-Host "[3/3] Environment ready. Use 'pnpm dev' to launch local dev servers." -ForegroundColor Cyan
