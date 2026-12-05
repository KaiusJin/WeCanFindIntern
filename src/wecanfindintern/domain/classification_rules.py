"""Taxonomy enums and static keyword rules for job classification."""

from __future__ import annotations

from enum import StrEnum

CLASSIFICATION_VERSION = 1

class OpportunityType(StrEnum):
    INTERNSHIP = "internship"
    CO_OP = "co_op"
    NEW_GRAD = "new_grad"
    APPRENTICESHIP = "apprenticeship"
    REGULAR = "regular"
    CONTRACT = "contract"
    TEMPORARY = "temporary"
    SEASONAL = "seasonal"
    UNKNOWN = "unknown"


class ScheduleType(StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    FLEXIBLE = "flexible"
    UNKNOWN = "unknown"


class JobCategory(StrEnum):
    SOFTWARE_ENGINEERING = "software_engineering"
    DATA_AI = "data_ai"
    CYBERSECURITY = "cybersecurity"
    CLOUD_DEVOPS = "cloud_devops"
    QA_TESTING = "qa_testing"
    PRODUCT_DESIGN = "product_design"
    PRODUCT_MANAGEMENT = "product_management"
    IT_SUPPORT = "it_support"
    HARDWARE_EMBEDDED = "hardware_embedded"
    RESEARCH = "research"
    BUSINESS_OPERATIONS = "business_operations"
    FINANCE = "finance"
    MARKETING_SALES = "marketing_sales"
    HUMAN_RESOURCES = "human_resources"
    HEALTHCARE = "healthcare"
    EDUCATION = "education"
    SKILLED_TRADES = "skilled_trades"
    ENGINEERING = "engineering"
    ARCHITECTURE_PLANNING = "architecture_planning"
    LEGAL = "legal"
    CUSTOMER_SERVICE = "customer_service"
    SUPPLY_CHAIN = "supply_chain"
    ADMINISTRATIVE = "administrative"
    OTHER = "other"


CATEGORY_RULES: tuple[tuple[JobCategory, tuple[str, ...]], ...] = (
    (
        JobCategory.CYBERSECURITY,
        (
            "cybersecurity",
            "cyber security",
            "security engineer",
            "information security",
            "soc analyst",
            "penetration test",
            "threat intelligence",
        ),
    ),
    (
        JobCategory.DATA_AI,
        (
            "machine learning",
            "ml engineer",
            "artificial intelligence",
            "ai engineer",
            "ai researcher",
            "data intern",
            "analytics intern",
            "data scientist",
            "data engineer",
            "data analyst",
            "analytics engineer",
            "business intelligence",
        ),
    ),
    (
        JobCategory.CLOUD_DEVOPS,
        (
            "devops",
            "site reliability",
            "sre",
            "cloud engineer",
            "platform engineer",
            "infrastructure engineer",
            "release engineer",
        ),
    ),
    (
        JobCategory.QA_TESTING,
        (
            "quality assurance",
            "qa engineer",
            "test engineer",
            "software tester",
            "automation tester",
            "sdet",
        ),
    ),
    (
        JobCategory.HARDWARE_EMBEDDED,
        (
            "embedded",
            "firmware",
            "hardware engineer",
            "electrical engineer",
            "fpga",
            "robotics engineer",
            "systems engineering intern",
        ),
    ),
    (
        JobCategory.SOFTWARE_ENGINEERING,
        (
            "software",
            "developer",
            "frontend",
            "front end",
            "backend",
            "back end",
            "full stack",
            "fullstack",
            "mobile engineer",
            "ios developer",
            "android developer",
            "web engineer",
        ),
    ),
    (
        JobCategory.PRODUCT_DESIGN,
        ("product designer", "ux designer", "ui designer", "user experience"),
    ),
    (
        JobCategory.PRODUCT_MANAGEMENT,
        (
            "product manager",
            "product management",
            "product owner",
            "technical program manager",
            "technical project manager",
        ),
    ),
    (
        JobCategory.IT_SUPPORT,
        (
            "it support",
            "technical support",
            "help desk",
            "service desk",
            "systems administrator",
            "network administrator",
        ),
    ),
    (
        JobCategory.RESEARCH,
        ("research assistant", "research scientist", "research intern", "researcher"),
    ),
    (
        JobCategory.FINANCE,
        (
            "financial analyst",
            "accounting",
            "accountant",
            "audit",
            "investment",
            "finance",
            "portfolio engineering",
        ),
    ),
    (
        JobCategory.MARKETING_SALES,
        ("marketing", "sales", "business development", "account executive"),
    ),
    (
        JobCategory.HUMAN_RESOURCES,
        ("human resources", "hr coordinator", "recruiter", "talent acquisition"),
    ),
    (
        JobCategory.HEALTHCARE,
        ("nurse", "clinical", "pharmac", "medical", "healthcare"),
    ),
    (
        JobCategory.EDUCATION,
        ("teacher", "instructor", "teaching assistant", "educator", "tutor"),
    ),
    (
        JobCategory.SKILLED_TRADES,
        ("electrician", "mechanic", "technician", "welder", "plumber", "carpenter"),
    ),
    (
        JobCategory.ARCHITECTURE_PLANNING,
        (
            "architectural designer",
            "architectural technologist",
            "architect intern",
            "urban planner",
            "environmental planner",
            "landscape architect",
        ),
    ),
    (
        JobCategory.ENGINEERING,
        (
            "mechanical engineer",
            "mechanical engineering",
            "civil engineer",
            "civil engineering",
            "chemical engineer",
            "chemical engineering",
            "environmental engineer",
            "field engineer",
            "field engineering",
            "manufacturing engineer",
            "industrial engineer",
            "process engineer",
            "engineering intern",
        ),
    ),
    (
        JobCategory.LEGAL,
        ("lawyer", "legal counsel", "paralegal", "legal assistant", "compliance counsel"),
    ),
    (
        JobCategory.CUSTOMER_SERVICE,
        ("customer service", "customer success", "client service", "support representative"),
    ),
    (
        JobCategory.SUPPLY_CHAIN,
        ("supply chain", "logistics", "procurement", "buyer", "inventory planner"),
    ),
    (
        JobCategory.ADMINISTRATIVE,
        ("administrative assistant", "office administrator", "executive assistant"),
    ),
    (
        JobCategory.BUSINESS_OPERATIONS,
        ("business analyst", "operations", "project coordinator", "program coordinator"),
    ),
)

SUBCATEGORY_RULES: dict[str, tuple[str, ...]] = {
    "frontend": ("frontend", "front end", "react", "angular", "vue"),
    "backend": ("backend", "back end", "api development", "server side"),
    "full_stack": ("full stack", "fullstack"),
    "mobile": ("mobile", "ios", "android", "react native", "flutter"),
    "game_development": ("game developer", "gameplay", "unity", "unreal engine"),
    "data_engineering": ("data engineer", "etl", "data pipeline", "spark"),
    "data_science": ("data scientist", "statistical modeling", "data science"),
    "machine_learning": ("machine learning", "deep learning", "ml engineer"),
    "generative_ai": ("generative ai", "large language model", "llm", "rag"),
    "business_intelligence": ("business intelligence", "power bi", "tableau"),
    "devops": ("devops", "ci cd", "continuous integration"),
    "site_reliability": ("site reliability", "sre"),
    "cloud": ("cloud engineer", "aws", "azure", "gcp"),
    "application_security": ("application security", "appsec"),
    "security_operations": ("soc analyst", "security operations", "incident response"),
    "embedded": ("embedded", "microcontroller", "rtos"),
    "firmware": ("firmware",),
    "robotics": ("robotics", "ros"),
    "automation_testing": ("test automation", "automation tester", "selenium", "cypress"),
    "ux_ui": ("ux", "ui design", "user experience", "figma"),
}

SKILL_RULES: dict[str, tuple[str, ...]] = {
    # Languages and scripting
    "python": ("python",),
    "java": ("java",),
    "javascript": ("javascript", "js"),
    "typescript": ("typescript",),
    "c": ("c language", "c programming"),
    "cpp": ("c++", "cpp"),
    "csharp": ("c#", "c sharp"),
    "go": ("golang", "go language"),
    "rust": ("rust",),
    "sql": ("sql",),
    "r": ("r programming", "r language"),
    "swift": ("swift",),
    "kotlin": ("kotlin",),
    "dart": ("dart",),
    "php": ("php",),
    "ruby": ("ruby",),
    "scala": ("scala",),
    "bash": ("bash", "bash scripting"),
    "powershell": ("powershell",),
    "matlab": ("matlab",),
    "solidity": ("solidity",),

    # Web and application frameworks
    "react": ("react", "reactjs", "react.js"),
    "angular": ("angular",),
    "vue": ("vue", "vuejs", "vue.js"),
    "nextjs": ("next.js", "nextjs"),
    "nuxt": ("nuxt", "nuxt.js"),
    "svelte": ("svelte",),
    "jquery": ("jquery",),
    "redux": ("redux",),
    "tailwind": ("tailwind", "tailwind css"),
    "bootstrap": ("bootstrap",),
    "html": ("html", "html5"),
    "css": ("css", "css3"),
    "webpack": ("webpack",),
    "vite": ("vite",),
    "nodejs": ("node.js", "nodejs"),
    "express": ("express.js", "expressjs"),
    "nestjs": ("nestjs", "nest.js"),
    "django": ("django",),
    "flask": ("flask",),
    "fastapi": ("fastapi",),
    "spring": ("spring boot", "spring framework"),
    "dotnet": (".net", "asp.net"),
    "rails": ("ruby on rails", "rails framework"),
    "laravel": ("laravel",),
    "graphql": ("graphql",),
    "grpc": ("grpc",),
    "protobuf": ("protobuf", "protocol buffers"),
    "rest_api": ("rest api", "restful"),
    "websockets": ("websocket", "websockets"),

    # Cloud, infrastructure, and observability
    "aws": ("aws", "amazon web services"),
    "azure": ("azure",),
    "gcp": ("gcp", "google cloud"),
    "cloudflare": ("cloudflare",),
    "vercel": ("vercel",),
    "heroku": ("heroku",),
    "openstack": ("openstack",),
    "serverless": ("serverless",),
    "docker": ("docker", "containerization"),
    "kubernetes": ("kubernetes", "k8s"),
    "terraform": ("terraform",),
    "pulumi": ("pulumi",),
    "helm": ("helm", "helm charts"),
    "ansible": ("ansible",),
    "jenkins": ("jenkins",),
    "github_actions": ("github actions",),
    "gitlab_ci": ("gitlab ci",),
    "circleci": ("circleci", "circle ci"),
    "argocd": ("argocd", "argo cd"),
    "linux": ("linux",),
    "git": ("git", "github", "gitlab"),
    "nginx": ("nginx",),
    "apache": ("apache http server",),
    "prometheus": ("prometheus",),
    "grafana": ("grafana",),
    "elasticsearch": ("elasticsearch", "elastic search"),

    # Databases, data engineering, and analytics
    "postgresql": ("postgresql", "postgres"),
    "mysql": ("mysql",),
    "mongodb": ("mongodb",),
    "redis": ("redis",),
    "sqlite": ("sqlite",),
    "oracle": ("oracle database", "oracle db"),
    "sql_server": ("sql server", "microsoft sql server"),
    "dynamodb": ("dynamodb", "dynamo db"),
    "cassandra": ("cassandra",),
    "snowflake": ("snowflake",),
    "bigquery": ("bigquery", "big query"),
    "redshift": ("redshift",),
    "databricks": ("databricks",),
    "dbt": ("dbt",),
    "airflow": ("airflow", "apache airflow"),
    "kafka": ("kafka", "apache kafka"),
    "flink": ("flink", "apache flink"),
    "spark": ("apache spark", "pyspark"),
    "numpy": ("numpy",),
    "pandas": ("pandas",),
    "scipy": ("scipy",),
    "matplotlib": ("matplotlib",),

    # Machine learning and AI
    "pytorch": ("pytorch",),
    "tensorflow": ("tensorflow",),
    "scikit_learn": ("scikit-learn", "sklearn"),
    "keras": ("keras",),
    "xgboost": ("xgboost",),
    "lightgbm": ("lightgbm",),
    "opencv": ("opencv", "open cv"),
    "hugging_face": ("hugging face", "huggingface"),
    "transformers": ("transformers library", "transformer models"),
    "llm": ("large language model", "llm"),
    "ai_agents": (
        "ai agent",
        "ai agents",
        "agentic ai",
        "agentic workflow",
        "autonomous agent",
        "multi agent system",
        "multi-agent system",
    ),
    "langchain": ("langchain",),
    "langgraph": ("langgraph",),
    "llamaindex": ("llamaindex", "llama index"),
    "semantic_kernel": ("semantic kernel",),
    "autogen": ("autogen", "auto gen"),
    "crewai": ("crewai", "crew ai"),
    "openai": ("openai", "open ai"),
    "azure_openai": ("azure openai",),
    "anthropic": ("anthropic", "claude api"),
    "gemini": ("gemini api", "google gemini"),
    "vertex_ai": ("vertex ai", "vertexai"),
    "rag": ("retrieval augmented generation", "retrieval-augmented generation", "rag"),
    "embeddings": ("embeddings", "text embedding"),
    "vector_database": ("vector database", "vector databases", "vector db"),
    "vector_search": ("vector search", "similarity search"),
    "prompt_engineering": ("prompt engineering", "prompt design"),
    "function_calling": ("function calling", "function-calling"),
    "tool_calling": ("tool calling", "tool-calling"),
    "mcp": ("model context protocol", "mcp server", "mcp tool"),
    "fine_tuning": ("fine tuning", "fine-tuning", "finetuning"),
    "rlhf": ("rlhf", "reinforcement learning from human feedback"),
    "lora": ("lora fine tuning", "low rank adaptation"),
    "model_evaluation": ("model evaluation", "llm evaluation", "llm evals"),
    "guardrails": ("guardrails", "ai safety guardrails"),
    "pinecone": ("pinecone",),
    "weaviate": ("weaviate",),
    "milvus": ("milvus",),
    "qdrant": ("qdrant",),
    "chroma": ("chroma db", "chromadb"),
    "faiss": ("faiss",),
    "litellm": ("litellm",),
    "ollama": ("ollama",),
    "mlflow": ("mlflow",),
    "nlp": ("natural language processing", "nlp"),

    # Testing, security, and collaboration tools
    "pytest": ("pytest",),
    "junit": ("junit",),
    "jest": ("jest",),
    "mocha": ("mocha",),
    "playwright": ("playwright",),
    "selenium": ("selenium",),
    "postman": ("postman",),
    "oauth": ("oauth", "oauth2", "oauth 2"),
    "jwt": ("jwt", "json web token"),
    "cybersecurity": ("cybersecurity", "cyber security"),
    "splunk": ("splunk",),
    "siem": ("siem",),
    "microservices": ("microservices", "microservice architecture"),
    "agile": ("agile", "scrum"),
    "jira": ("jira",),
    "figma": ("figma",),
    "microsoft_office": ("microsoft office", "ms office"),
    "microsoft_365": ("microsoft 365", "office 365", "m365"),
    "microsoft_word": ("microsoft word", "ms word"),
    "excel": ("microsoft excel", "excel spreadsheet"),
    "powerpoint": ("microsoft powerpoint", "powerpoint"),
    "outlook": ("outlook", "microsoft outlook", "outlook email"),
    "microsoft_teams": ("microsoft teams", "ms teams"),
    "sharepoint": ("sharepoint",),
    "onedrive": ("onedrive", "one drive"),
    "google_workspace": ("google workspace", "g suite"),
    "google_docs": ("google docs",),
    "google_sheets": ("google sheets",),
    "google_slides": ("google slides",),
    "slack": ("slack",),
    "zoom": ("zoom meetings", "zoom video"),
    "notion": ("notion",),
    "confluence": ("confluence",),
    "acrobat": ("adobe acrobat", "acrobat reader"),
    # Operating systems and desktop environments
    "windows": ("windows", "windows 10", "windows 11"),
    "macos": ("macos", "mac os", "os x"),
    "ios": ("ios",),
    "android": ("android",),
    "ubuntu": ("ubuntu",),
    "debian": ("debian",),
    "red_hat": ("red hat", "rhel"),
    "centos": ("centos",),
    "unix": ("unix",),
    "chrome_os": ("chrome os", "chromeos"),
    "power_bi": ("power bi",),
    "tableau": ("tableau",),
}

REQUIREMENT_RULES: dict[str, tuple[str, ...]] = {
    "visa_sponsorship_available": ("visa sponsorship available", "will sponsor"),
    "no_visa_sponsorship": ("no sponsorship", "unable to sponsor", "will not sponsor"),
    "security_clearance": ("security clearance", "secret clearance", "top secret"),
    "driver_license": ("driver s license", "drivers license", "valid driving licence"),
    "travel_required": ("travel required", "willingness to travel", "able to travel"),
    "relocation_available": ("relocation assistance", "relocation package"),
    "weekend_shift": ("weekend shift", "weekends required"),
    "evening_shift": ("evening shift", "night shift", "overnight shift"),
}

