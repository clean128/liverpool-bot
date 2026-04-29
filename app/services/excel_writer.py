from openpyxl import Workbook

def save_to_excel(df, output_path):
    wb = Workbook()
    ws = wb.active

    # header
    ws.append(list(df.columns))

    for row in df.itertuples(index=False):
        ws.append(list(row))

    wb.save(output_path)