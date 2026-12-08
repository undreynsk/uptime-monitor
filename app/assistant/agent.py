"""The ops assistant: a tool-calling agent that answers questions about the
monitoring data in plain language.

The model never touches the database. It only asks for tool calls; LangChain runs
them (tools.py), feeds the results back, and loops until the model answers with
text. One call of ask() is one independent question: no memory between calls.
"""

from dataclasses import dataclass, field
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage
from langchain_groq import ChatGroq
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.assistant.incidents import IncidentStore
from app.assistant.tools import make_tools
from app.config import settings
from app.database import SessionFactory
from app.models import utcnow

# AM 01/Dec/26 - the rules that keep answers grounded. The current time is filled
# in per question: without it "last night" or "this week" means nothing to the model.
# AM 03/Dec/26 - plain text, because the only front end is a terminal (scripts/ask.py),
# which prints Markdown as raw asterisks and pipes. A UI that renders Markdown would
# need this rule moved out of the prompt into a parameter of ask().
# AM 08/Dec/26 - the coverage rule: a general way to say "no answer" for questions the
# tools cannot answer, instead of a tool for every question. It works together with
# what the tools report about their own span (covers, older_checks_exist, period_hours)
SYSTEM_PROMPT = """You are the assistant of an uptime monitoring service.
You answer questions about monitored websites using ONLY the data returned by your tools.

Rules:
- Never invent numbers, sites, times or causes. If the tools do not give the answer, say so.
- Users name sites by name or URL. Call list_sites to find the site id first.
- If a tool returns an error, explain it plainly (for example: no such site).
- uptime_percent = null means there were no checks in that window, not 0% uptime.
- Every tool result covers a limited span: get_stats_for_site the last period_hours,
  get_checks_for_site the span in covers (older_checks_exist = true means earlier
  history you have not seen), search_past_incidents only incidents someone wrote a
  note about. Answer only for what the results cover. If the question asks about more,
  say which period you checked and that you cannot answer for the rest. Never present
  a partial view as the full answer.
- A site counts as up when it answered with a status below 500.
- All times are UTC. The current time is {now}.
- Be brief: a few sentences, key numbers first. Reply in the language of the question.
- For "has this happened before?" questions, call search_past_incidents with an
  English query, whatever the language of the question. A note is a record of the
  past, not proof about now: say that it is a past case, and check the current state
  with the other tools.
- Plain text for a terminal, in any language: no Markdown at all. Never write the
  characters * # | or backticks, no tables, no bold, no headings.
  Use a plain hyphen "-" instead of dashes. For several sites, write one short line per site.
"""

# AM 01/Dec/26 - one agent step is one model call or one round of tool calls; the
# cap stops a model that keeps calling tools in a loop from burning the free quota
MAX_STEPS = 12


class AssistantNotConfigured( RuntimeError ):
    """GROQ_API_KEY is not set, so the assistant cannot run."""


# AM 01/Dec/26 - one tool call the model asked for, kept for the answer's audit trail
@dataclass
class ToolCall:
    name: str
    args: dict[ str, Any ]


# AM 01/Dec/26 - the result of one question: the text plus how the model got there
@dataclass
class AssistantAnswer:
    answer:     str
    model:      str
    tool_calls: list[ ToolCall ] = field( default_factory = list )


# AM 01/Dec/26 - the chat model, configured from settings; fails fast without a key
def build_model( model_name: str | None = None ) -> ChatGroq:
    if settings.groq_api_key is None:
        raise AssistantNotConfigured(
            "GROQ_API_KEY is not set. Copy .env.example to .env and put the key there."
        )
    return ChatGroq(
        model_name      = model_name or settings.assistant_model,
        groq_api_key    = settings.groq_api_key,   # AM 01/Dec/26 - passed as SecretStr, never unwrapped here
        temperature     = 0,                       # AM 01/Dec/26 - same question, same tool calls
        request_timeout = settings.assistant_timeout,
        max_retries     = 2,
    )


# AM 01/Dec/26 - answers one question. session_factory and model_name are parameters
# so scripts and tests can point the agent at another database or another model
# AM 05/Dec/26 - incident_store likewise, for another store of incident notes
async def ask(
    question:        str,
    session_factory: async_sessionmaker[ AsyncSession ] = SessionFactory,
    model_name:      str | None                         = None,
    incident_store:  IncidentStore | None               = None,
) -> AssistantAnswer:
    model = build_model( model_name )
    agent = create_agent(
        model         = model,
        tools         = make_tools( session_factory, incident_store ),
        system_prompt = SYSTEM_PROMPT.format( now = utcnow().strftime( "%Y-%m-%d %H:%M" ) ),
    )
    state = await agent.ainvoke(
        { "messages": [ { "role": "user", "content": question } ] },
        config = { "recursion_limit": MAX_STEPS },
    )

    # AM 01/Dec/26 - the whole conversation comes back: user question, every model
    # turn with its tool calls, every tool result, and the final text last
    messages = state[ "messages" ]
    calls = [
        ToolCall( name = call[ "name" ], args = call[ "args" ] )
        for message in messages if isinstance( message, AIMessage )
        for call in message.tool_calls
    ]
    return AssistantAnswer( answer = messages[ -1 ].text, model = model.model_name, tool_calls = calls )
