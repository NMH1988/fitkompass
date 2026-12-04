"""One chat turn: guard -> the agent and its tools (a knowledge base search among them) -> answer.

`run_turn()` runs the turn as the LangGraph graph in `src/agent/graph.py` (T9.2), whose nodes use
this package's helpers, and turns its errors into fixed messages. The user's question goes only
inside <user_input> in the user message; the chunks a search finds come back only inside <sources>
in that search's tool message (T9.3, `src/agent/search.py`); neither is ever put into the system
prompt (.claude/rules/security-privacy.md). Both are escaped first (`src/prompt_data.py`), so no
text can close or open a block (T3.4). The profile is never in the messages: the tools read it from
the app (T9.3). The rewrites from query translation are used only for the search and shown in the
app. Tool results reach the model only as tool messages (T4.4). Every error a user can cause or meet
ends as a TurnResult with a fixed message, so the app shows it in the answer and keeps the chat
history (AC-13). The answer's language is the app's language control (en or de), passed in as a
fixed value: the code joins that language's part of the owner's prompt to the end of the system
prompt, and nothing the user types picks it (T7.2).

The modules, by concern (T10.10): `results` (the turn's result, its parts and errors), `prompts`
(the answer prompt and its version), `retrieval` (`find_chunks()` and its filters), `citations`
(the <sources> block, the [S#] citations, the source cards, the manifest and the knowledge base
summary), `markdown` (escaping, image removal, the paced writer), `messages` (the model messages,
the history's trimming and the fixed texts), `answer` (`stream_reply()`, `answer_with_tools()`)
and `turn` (`TurnDeps`, `TurnCallbacks`, `run_turn()` and its log line). This file only gathers
their public names, so callers read every one as `chat.<name>`: a test that patches a name on the
package reaches only callers that read it so, and a module of the package that uses a name of
another module is patched on that module (tests/test_chat_package.py).
"""

from src.chat.answer import answer_with_tools, stream_reply
from src.chat.citations import (
    KnowledgeBaseSummary,
    cited_labels,
    format_authors,
    format_sources,
    knowledge_base_summary,
    manifest_by_id,
    source_cards,
    sources_block,
    strip_citations,
)
from src.chat.markdown import PacedWriter, escape_markdown, markdown_url, remove_images
from src.chat.messages import (
    build_messages,
    exchange_messages,
    fixed_text,
    memory_text,
    trim_history,
    user_message,
)
from src.chat.prompts import Prompt, answer_system_prompt, load_system_prompt, prompt_version
from src.chat.results import (
    Correction,
    PromptMissingError,
    SearchDetails,
    SourceCard,
    Step,
    ToolLoopError,
    TurnKind,
    TurnResult,
)
from src.chat.retrieval import find_chunks, search_queries
from src.chat.turn import TurnCallbacks, TurnDeps, run_turn

__all__ = [
    "Correction",
    "KnowledgeBaseSummary",
    "PacedWriter",
    "Prompt",
    "PromptMissingError",
    "SearchDetails",
    "SourceCard",
    "Step",
    "ToolLoopError",
    "TurnCallbacks",
    "TurnDeps",
    "TurnKind",
    "TurnResult",
    "answer_system_prompt",
    "answer_with_tools",
    "build_messages",
    "cited_labels",
    "escape_markdown",
    "exchange_messages",
    "find_chunks",
    "fixed_text",
    "format_authors",
    "format_sources",
    "knowledge_base_summary",
    "load_system_prompt",
    "manifest_by_id",
    "markdown_url",
    "memory_text",
    "prompt_version",
    "remove_images",
    "run_turn",
    "search_queries",
    "source_cards",
    "sources_block",
    "stream_reply",
    "strip_citations",
    "trim_history",
    "user_message",
]
