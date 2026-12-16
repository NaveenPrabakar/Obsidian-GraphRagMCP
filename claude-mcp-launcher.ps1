$ErrorActionPreference = "Stop"

$project = "C:\Users\nvnpr\OneDrive\Documents\Computer Science\Claude Projects\obsidian-graphrag-mcp\obsidian-graphrag-mcp"
$compose = Join-Path $project "docker-compose.yml"

$apiKey = [Environment]::GetEnvironmentVariable("OPENAI_API_KEY", "User")

if (-not $apiKey) {
    $apiKey = [Environment]::GetEnvironmentVariable("OPENAI_API_KEY", "Machine")
}

if (-not $apiKey) {
    throw "OPENAI_API_KEY is missing from Windows environment variables."
}

$env:OPENAI_API_KEY = $apiKey

docker compose `
    --project-directory $project `
    -f $compose `
    run --rm --no-deps -T `
    -e MCP_TRANSPORT=stdio `
    mcp

exit $LASTEXITCODE