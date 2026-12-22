import aiohttp
import discord

from discord.ext import commands

LLAMA_URL = "http://localhost:8080/v1/chat/completions"
MODEL = "unsloth/Qwen4-35B-A3B-GGUF:UD-Q3_K_XL"

SYSTEM_PROMPT = (
    "You are emogit, the discord bot of this server.\n"
    "User messages are prefixed with \"DisplayName:\" to tell senders apart.\n"
    "Your own past messages appear as your previous turns.\n"
    "Respond like a chat message: casual, short, rude, and swearing is fine.\n"
    "Don't sound like an AI assistant.\n"
    "Markdown works but keep it light, no headers or tables."
)

HISTORY_LIMIT = 25       # how many past channel messages to send as context
REQUEST_TIMEOUT = 600    # seconds before we give up on the model
DISCORD_MSG_LIMIT = 2000


class LLM(commands.Cog):
    """Talks to the local llama-server via the OpenAI-compatible endpoint."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="ask", help="Sends your message to the local LLM and replies with its completion")
    async def ask(self, ctx: commands.Context, *, query: str):
        messages = await self.build_history(ctx, query)

        payload = {
            "model": MODEL,
            "messages": messages,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }

        async with ctx.typing():
            try:
                timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(LLAMA_URL, json=payload) as resp:
                        if resp.status != 200:
                            body = await resp.text()
                            await ctx.send(f"llama-server returned {resp.status}: {body[:500]}")
                            return
                        data = await resp.json()
            except aiohttp.ClientError as e:
                await ctx.send(f"couldn't reach llama-server: {e}")
                return

        try:
            content = data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, AttributeError):
            await ctx.send(f"unexpected response shape: {data}")
            return

        if not content:
            await ctx.send("the model returned an empty response")
            return

        for i in range(0, len(content), DISCORD_MSG_LIMIT):
            await ctx.send(content[i:i + DISCORD_MSG_LIMIT])

    async def build_history(self, ctx: commands.Context, query: str) -> list:
        """System prompt + last HISTORY_LIMIT channel messages (oldest first), plus the query.

        - the invoking message is not included (it becomes the query)
        - other bots are skipped
        - this bot's messages become assistant turns
        - human messages are prefixed with the user's display name
        """
        history = []
        async for msg in ctx.channel.history(limit=HISTORY_LIMIT + 1):
            if msg.id == ctx.message.id:
                continue
            if msg.author.bot and msg.author.id != self.bot.user.id:
                continue
            if not msg.content:
                continue

            if msg.author.id == self.bot.user.id:
                history.append({"role": "assistant", "content": msg.content})
            else:
                history.append({"role": "user",
                                "content": f"{msg.author.display_name}: {msg.content}"})

        history.reverse()  # history() is newest-first, the API wants oldest-first
        history.append({"role": "user", "content": query})
        return [{"role": "system", "content": SYSTEM_PROMPT}] + history


async def setup(bot: commands.Bot):
    await bot.add_cog(LLM(bot))