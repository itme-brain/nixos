"""
title: Finish Movie Turn
description: Let Inkling acknowledge a movie job without polling it in chat.
"""
from open_webui.utils.tool_calling import final_answer_payload


class Filter:
    async def request(self, body: dict, __request__=None) -> dict:
        if __request__ is not None and getattr(__request__.state, "rigby_movie_reply_only", False):
            return final_answer_payload(body)
        return body
