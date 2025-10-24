# Coinfinder Scraper

This repository contains a small Python utility that collects coin metadata from Numista's paginated catalogue.

## Setup

```bash
python -m pip install -r requirements.txt
```

## Usage

```bash
python scraper.py "https://en.numista.com/catalogue/index.php?r=&st=1&cat=y&im1=&im2=&ru=&ie=&ca=3&no=&v=&a=1750-2025&dg=&i=&b=&m=1&f=&t=&t2=&w=&mt=&u=&g=&c=&wi=&sw=&p=1" --output coins.csv
```

- `--max-pages` limits how many pages are requested (helpful while testing).
- `--delay` inserts a pause in seconds between page requests to keep traffic polite.
- When `--output` is omitted, the script writes CSV rows to stdout.

Each row contains the following columns:

```
start,end,Ag,g,N,country,denomination,currency
```
