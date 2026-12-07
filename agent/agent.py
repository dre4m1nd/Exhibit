"""Build the read-only ReAct agent a review runs on."""

from __future__ import annotations

from agentscope.agent import Agent, ContextConfig, ReActConfig
from agentscope.credential import OpenAICredential
from agentscope.middleware import ReplyBudgetControlMiddleware
from agentscope.model import OpenAIChatModel
from agentscope.tool import Toolkit

from .config import Config
from .prompt_loader import get_system_prompt
from .sandbox import Sandbox
from .tools import build_fs_tools, build_git_tools

#: A review peaks near 70-90k tokens, while the framework default only
#: compresses at 80% of the model window. Compress at a quarter of the window
#: and cap a single tool result so the loop stays bounded.
CONTEXT_CONFIG = ContextConfig(
    tool_result_limit=1_500,
    trigger_ratio=0.25,
    reserve_ratio=0.1,
)


def build_agent(
    task: str,
    config: Config,
    model_name: str | None = None,
    *,
    sandbox: Sandbox,
    prompt_override: str | None = None,
    tools: bool = True,
) -> Agent:
    """Create one read-only agent bound to a task, a model, and a workspace.

    Args:
        task: One of ``agent.prompt_loader.TASKS``.
        config: The runtime configuration.
        model_name: Model override, defaults to ``config.model``.
        sandbox: The workspace the tools may read.
        prompt_override: System prompt to use instead of the task prompt.
        tools: Set False for the report pass, which only reads evidence.
    """
    model = OpenAIChatModel(
        credential=OpenAICredential(
            api_key=config.api_key,
            base_url=config.base_url,
        ),
        model=model_name or config.model,
        stream=True,
        parameters=OpenAIChatModel.Parameters(
            max_tokens=config.max_output_tokens,
        ),
        client_kwargs={"timeout": config.request_timeout},
    )
    toolkit = Toolkit(
        tools=[*build_fs_tools(sandbox), *build_git_tools(sandbox)]
        if tools
        else []
    )
    return Agent(
        name="Exhibit",
        system_prompt=prompt_override or get_system_prompt(task),
        model=model,
        toolkit=toolkit,
        react_config=ReActConfig(max_iters=config.max_iters),
        context_config=CONTEXT_CONFIG,
        # The framework's budget middleware is the cost ceiling: once the
        # weighted token budget is spent it forces the agent to wrap up.
        middlewares=[
            ReplyBudgetControlMiddleware(token_budget=config.max_total_tokens)
        ],
    )


__all__ = ["CONTEXT_CONFIG", "build_agent"]
