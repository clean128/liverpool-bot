from imapclient import IMAPClient
import pyzmail
import re
import os

def get_latest_code():
    server = IMAPClient(os.getenv("IMAP_SERVER"))
    server.login(os.getenv("EMAIL_USER"), os.getenv("EMAIL_PASS"))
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