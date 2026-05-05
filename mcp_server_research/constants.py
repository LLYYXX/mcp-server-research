"""Signal patterns, regex patterns, and scoring thresholds."""

from __future__ import annotations

ALL_SOURCE_EXTS = {'.tsx', '.mjs', '.js', '.go', '.cjs', '.ts', '.jsx', '.java', '.py'}

API_SCORE_THRESHOLD = 4

DOUBLE_SERIAL_HTTP_CALL = ['requests\\.(get|post|put|delete)\\s*\\(', 'httpx\\.(get|post|put|delete)\\s*\\(', 'await\\s+.*\\.(?:get|post|put|delete)\\s*\\(', '\\bfetch\\s*\\(', 'http\\.(Get|Post)\\s*\\(']

DOUBLE_SERIAL_JSON_READ = ['\\.json\\s*\\(', 'json\\.loads?\\s*\\(', '\\.text\\b', 'JSON\\.parse\\s*\\(']

DOUBLE_SERIAL_MCP_WRAP = ['TextContent\\s*\\(', 'content\\s*=\\s*\\[', 'json\\.dumps\\s*\\(', 'JSON\\.stringify\\s*\\(', 'return\\s+.*response.*\\.json', 'tool_result']

EXCLUDED_DIRS = {'.pytest_cache', 'venv', '.next', '.tox', 'out', '.git', 'build', 'dist', '__pycache__', '.nuxt', '.mypy_cache', 'target', 'vendor', '.venv', 'node_modules'}

GO_EXTS = {'.go'}

HTTP_CLIENT_PATTERNS_GO = {'imports': ['"net/http"'], 'calls': ['http\\.(Get|Post|Do|NewRequest)\\s*\\(', 'http\\.Client\\b'], 'libraries': ['net/http']}

HTTP_CLIENT_PATTERNS_JS = {'imports': ['(?:require|import)\\s*(?:\\(?\\s*[\'"])(axios|got|node-fetch)[\'"]'], 'calls': ['\\bfetch\\s*\\(', 'axios\\.(get|post|put|delete|patch)\\s*\\(', '\\bgot\\s*\\(', '\\.json\\s*\\(\\s*\\)'], 'libraries': ['fetch', 'axios', 'got', 'node-fetch']}

HTTP_CLIENT_PATTERNS_PYTHON = {'imports': ['^\\s*import\\s+requests\\b', '^\\s*from\\s+requests\\b', '^\\s*import\\s+httpx\\b', '^\\s*from\\s+httpx\\b', '^\\s*import\\s+aiohttp\\b', '^\\s*from\\s+aiohttp\\b', '^\\s*import\\s+urllib\\b', '^\\s*from\\s+urllib\\b'], 'calls': ['requests\\.(get|post|put|delete|patch|head|options)\\s*\\(', 'httpx\\.(get|post|put|delete|patch|head|options)\\s*\\(', '\\.request\\s*\\(', 'AsyncClient\\s*\\(', 'response\\.json\\s*\\('], 'libraries': ['requests', 'httpx', 'aiohttp', 'urllib']}

HYBRID_BOTH_THRESHOLD = 3

JAVA_EXTS = {'.java'}

JS_TS_EXTS = {'.ts', '.tsx', '.mjs', '.js', '.jsx', '.cjs'}

LOCAL_TOOLING_PATTERNS = {'filesystem': ['\\bpathlib\\b', '\\bos\\.listdir\\b', '\\bos\\.path\\b', '\\bopen\\s*\\(', '\\bos\\.makedirs\\b', '\\bfs\\.(readFile|writeFile|readdir)\\b', '\\bos\\.(ReadFile|WriteFile|ReadDir)\\b'], 'sqlite': ['\\bsqlite3\\b', '\\bbetter-sqlite3\\b', '\\bsql\\.Open\\b'], 'subprocess': ['\\bsubprocess\\b', '\\bos\\.system\\b', '\\bchild_process\\b', '\\bexec\\s*\\(', '\\bos/exec\\b', '\\bexec\\.Command\\b'], 'browser_automation': ['\\bplaywright\\b', '\\bpuppeteer\\b', '\\bselenium\\b', '\\bchromedp\\b'], 'local_app': ['\\bblender\\b', '\\bgimp\\b']}

MAX_FILE_SIZE = 2097152

MCP_FRAMEWORK_PATTERNS = ['FastMCP\\s*\\(', 'McpServer\\b', '\\bServer\\s*\\(', 'ListToolsRequest\\b', 'CallToolRequest\\b', '"tools/list"', '"tools/call"']

MCP_TOOL_PATTERNS = ['@(?:mcp|server)\\.tool\\b', '@tool\\b', 'mcp\\.tool\\s*\\(', 'server\\.tool\\s*\\(', '\\bTool\\s*\\(', 'register_tool\\s*\\(', 'add_tool\\s*\\(']

NATIVE_SCORE_THRESHOLD = 4

OPENAPI_FILE_GLOBS = ['**/openapi.json', '**/openapi.yaml', '**/openapi.yml', '**/openapi_spec.*', '**/openapi-spec.*']

OPENAPI_GENERATION_KEYWORDS = ['FastMCP.from_openapi', 'from_openapi', 'get_openapi', 'oas2mcp', 'openapi2mcp', 'openapi-mcp', 'mcp-openapi-proxy', 'openapi_mcp', 'mcpgen']

OPENAPI_KEYWORDS = ['openapi:', 'swagger:', 'paths:', '/openapi.json', 'openapi_schema', 'openapi_spec']

PYTHON_EXTS = {'.py'}

ROUTE_PATTERNS_GO = ['http\\.HandleFunc\\s*\\(', '(?:router|r|e|app)\\.(GET|POST|PUT|DELETE|PATCH|Handle|Add|Get|Post|Put|Delete)\\s*\\(', '\\.Handle\\s*\\(']

ROUTE_PATTERNS_JAVA = ['@(Get|Post|Put|Delete|Patch|Request)Mapping\\b']

ROUTE_PATTERNS_JS = ['(?:app|router)\\.(get|post|put|delete|patch|all)\\s*\\(', 'express\\.Router\\s*\\(', '\\.(get|post|put|delete|patch)\\s*\\(\\s*[\'\\"/]', 'export\\s+(?:async\\s+)?function\\s+(GET|POST|PUT|DELETE|PATCH)\\b']

ROUTE_PATTERNS_PYTHON = ['@(?:app|router)\\.(get|post|put|delete|patch|options|head)\\s*\\(', '\\bAPIRouter\\s*\\(', '\\.add_api_route\\s*\\(', '\\.route\\s*\\(']

SWAGGER_FILE_GLOBS = ['**/swagger.json', '**/swagger.yaml', '**/swagger.yml']

WEB_FRAMEWORK_PATTERNS = {'FastAPI': ['\\bFastAPI\\s*\\(', 'from\\s+fastapi\\b'], 'Flask': ['\\bFlask\\s*\\(', 'from\\s+flask\\b'], 'Django': ['from\\s+django\\b', 'django\\.'], 'Express': ['\\bexpress\\s*\\(', 'require\\s*\\(\\s*[\'\\"]express[\'\\"]', 'from\\s+[\'\\"]express[\'\\"]'], 'Hono': ['\\bHono\\s*\\(', 'from\\s+[\'\\"]hono[\'\\"]', 'require\\s*\\(\\s*[\'\\"]hono[\'\\"]'], 'Elysia': ['\\bElysia\\s*\\(', 'from\\s+[\'\\"]elysia[\'\\"]'], 'Next.js': ['from\\s+[\'\\"]next\\b', 'next/server', 'export\\s+(?:async\\s+)?function\\s+(GET|POST|PUT|DELETE|PATCH)\\b'], 'Koa': ['\\bKoa\\s*\\(', 'require\\s*\\(\\s*[\'\\"]koa[\'\\"]'], 'NestJS': ['@nestjs/', 'NestFactory'], 'Spring': ['@SpringBoot', 'SpringApplication'], 'Gin': ['gin\\.(Default|New)\\s*\\(', '"github\\.com/gin-gonic/gin"'], 'Echo': ['echo\\.(New|Group)\\s*\\(', '"github\\.com/labstack/echo"'], 'Fiber': ['fiber\\.(New|App)\\s*\\(', '"github\\.com/gofiber/fiber"']}


