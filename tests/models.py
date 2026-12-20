from uuid import uuid4
from copy import deepcopy
from agentscope.formatter import OpenAIChatFormatter
import asyncio

from agentscope.credential import OpenAICredential
from agentscope.message import TextBlock
from agentscope.model import ChatModelBase, ChatResponse


class DeterministicModel(ChatModelBase):
    def __init__(self, chunks=("hello", " world"), delay=0.0):
        super().__init__(OpenAICredential(api_key="offline"), "offline", self.Parameters())
        self.inputs = []
        self.formatter = OpenAIChatFormatter()
        self.chunks = chunks
        self.delay = delay

    async def count_tokens(self, messages, tools=None):
        return len(messages)

    async def __call__(self, messages, tools=None, tool_choice=None, **kwargs):
        self.inputs.append(deepcopy(messages))

        async def stream():
            block_id = uuid4().hex
            text = ""
            for chunk in self.chunks:
                await asyncio.sleep(self.delay)
                text += chunk
                yield ChatResponse(content=[TextBlock(id=block_id, text=chunk)], is_last=False)
            yield ChatResponse(content=[TextBlock(id=block_id, text=text)], is_last=True)

        return stream()
