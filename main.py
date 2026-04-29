from app.portals.liverpool import LiverpoolPortal
from app.services.report_processor import process_report
from app.services.excel_writer import save_to_excel
import os

def main():
    portal = LiverpoolPortal()
    portal.run()

    # files = os.listdir("downloads")
    # latest_file = sorted(files)[-1]
    # file_path = f"downloads/{latest_file}"

    # df = process_report(file_path)

    # output_path = f"output/final_report.xlsx"
    # save_to_excel(df, output_path)

    # print("Final report generated:", output_path)

if __name__ == "__main__":
    main()