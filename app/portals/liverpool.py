from playwright.sync_api import sync_playwright
import time
from app.services.email_reader import get_latest_code

class LiverpoolPortal:

    def __init__(self):
        self.url = "https://entrada-unica.liverpool.com.mx/merchandise/users"

    def run(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()

            page.goto(self.url)

            self.login(page)
            self.handle_2fa(page)
            self.download_report(page)

            browser.close()

    def click_
    def login(self, page):
        page.fill('input[name="email"]', 'YOUR_EMAIL')
        page.fill('input[name="password"]', 'YOUR_PASSWORD')
        page.click('button[type="submit"]')

    def handle_2fa(self, page):
        print("Waiting for email code...")

        code = None
        for _ in range(20):
            code = get_latest_code()
            if code:
                break
            time.sleep(3)

        if not code:
            raise Exception("2FA code not found")

        page.fill('input[name="code"]', code)
        page.click('button[type="submit"]')

    def download_report(self, page):
        page.wait_for_load_state("networkidle")

        page.click("text=Reportes")

        page.click("text=Ventas")

        with page.expect_download() as download_info:
            page.click("text=Descargar")

        download = download_info.value
        path = f"downloads/{download.suggested_filename}"
        download.save_as(path)

        print("Downloaded:", path)