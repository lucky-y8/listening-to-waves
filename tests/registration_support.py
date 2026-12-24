"""Use the real registration contract with an isolated mailbox in API tests."""

import re
from unittest.mock import AsyncMock, patch


def verified(client, credentials, *, invitation=None, locale="en"):
    from listening_ripples.monitoring import delivery

    request = {"email": credentials["email"], "locale": locale}
    if invitation:
        request["invitation_code"] = invitation
    with patch.object(delivery, "smtp_ready", return_value=True), \
         patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send:
        response = client.post("/api/v1/users/registration-code", json=request)
        assert response.status_code == 202, response.text
        send.assert_awaited_once()
        provider, recipient, _, body = send.await_args.args
        assert provider == "email" and recipient == {"recipient": credentials["email"]}
        code = re.search(r"(?<!\d)[0-9]{6}(?!\d)", body).group()
        assert code not in response.text
        return dict(credentials, email_code=code)
