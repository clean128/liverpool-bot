from imapclient import IMAPClient
import pyzmail
import re
import os

def get_latest_code():
    imap_server = os.getenv("IMAP_SERVER")
    email_user = os.getenv("EMAIL_USER")
    # Support both variable names.
    email_pass = os.getenv("EMAIL_PASS") or os.getenv("EMAIL_PASSWORD")

    if not imap_server or not email_user or not email_pass:
        raise ValueError("Missing IMAP_SERVER / EMAIL_USER / EMAIL_PASS(or EMAIL_PASSWORD) in environment")

    server = IMAPClient(imap_server)
    server.login(email_user, email_pass)
    server.select_folder('INBOX')

    messages = server.search(['UNSEEN'])

    for uid in reversed(messages):
        raw_message = server.fetch([uid], ['BODY[]', 'FLAGS'])
        message = pyzmail.PyzMessage.factory(raw_message[uid][b'BODY[]'])

        body = message.text_part.get_payload().decode(message.text_part.charset)

        match = re.search(r'\b\d{6}\b', body)
        if match:
            return match.group(0)

    return None