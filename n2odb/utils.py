import re

# utils.py or top of views.py
class Echo:
    """An object that implements just the write method of the file-like
    interface.
    """
    def write(self, value):
        return value

# ponytail: catches self-identified bots and scripts only; one faking a browser
# user agent passes. Add a crawler library if those turn up in the log.
_BOT_UA = re.compile(
    r'bot\b|crawl|spider|slurp|headless|phantomjs|selenium|playwright|puppeteer|curl|wget|'
    r'python|httpx|scrapy|java/|okhttp|go-http-client|libwww|node-fetch|axios|postman',
    re.IGNORECASE,
)


def _is_bot(user_agent):
    """True for a missing user agent or one that names a bot or script."""
    return not user_agent.strip() or bool(_BOT_UA.search(user_agent))


# ### ANALYTICS INSERTION: HELPER FUNCTION ###
def _log_user_action(request, action_type, payload, email=None, ids=None, count=None):
    try:
        from .models import UserAction

        if not request.session.session_key:
            request.session.save()

        # Save to DB with the specific email column populated
        UserAction.objects.create(
            session_key=request.session.session_key,
            action_type=action_type,
            filters=payload,
            user_email=email,
            result_count=count,
            download_ids=ids,
            is_bot=_is_bot(request.META.get('HTTP_USER_AGENT', '')),
            is_staff=request.user.is_staff,
        )
    except Exception as e:
        print(f"Analytics Error: {e}")