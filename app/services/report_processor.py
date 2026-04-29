import pandas as pd

def process_report(file_path):
    df = pd.read_excel(file_path)

    df['total_sales'] = df['quantity'] * df['price']

    total = df['total_sales'].sum()

    df['percentage'] = df['total_sales'] / total * 100

    return df