# CatalogBatcher

[Português](#português) · [English](#english)

## Português

O CatalogBatcher importa lotes de produtos de um CSV para um banco SQLite por uma página web local.

1. No Windows, abra [CatalogBatcher.bat](CatalogBatcher.bat). É preciso ter Python 3.11 ou mais recente. Na primeira execução, o lançador usa a internet para instalar as dependências em `.venv/launcher`.
2. Selecione um CSV e clique em **Validar arquivo**. Você pode baixar um [CSV de exemplo](examples/products.csv) pela própria página.
3. Confira a prévia e clique em **Confirmar importação**. Se aparecerem erros, use a linha, o campo e o motivo para corrigir o arquivo e enviá-lo novamente.

O lançador abre o navegador no endereço local. Se a aba não abrir, copie o endereço mostrado no terminal. Use `Ctrl+C` no terminal para encerrar. O banco fica em `data/catalog.sqlite3`.

### Formato do CSV

Use UTF-8, vírgula como separador e o cabeçalho `sku,name,price,stock` nessa ordem.

| Coluna | Regra |
| --- | --- |
| `sku` | De 1 a 80 caracteres em uma única linha. Preserva zeros à esquerda. Para verificar duplicatas, ignora espaços nas extremidades e diferenças entre maiúsculas e minúsculas. |
| `name` | De 1 a 200 caracteres. Use aspas quando o nome contiver vírgulas. |
| `price` | Valor maior ou igual a zero, com ponto decimal e até duas casas. O banco armazena o preço em centavos. |
| `stock` | Número inteiro maior ou igual a zero. |

O arquivo pode ter até 1 MiB e 2.000 produtos. A prévia exibe os primeiros 20 registros e expira em até 15 minutos. Se houver uma linha inválida, um SKU duplicado no arquivo ou no banco, ou uma falha durante a gravação, o lote inteiro é rejeitado.

### Desenvolvimento

Em um ambiente virtual com Python 3.11 ou mais recente ativo, execute na raiz do projeto.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m catalogbatcher.launcher
```

No Windows, `CatalogBatcher.bat --check` testa a inicialização com um SQLite temporário.

## English

CatalogBatcher imports a batch of products from CSV into SQLite through a local web page. The interface is in Brazilian Portuguese.

1. On Windows, open [CatalogBatcher.bat](CatalogBatcher.bat). Python 3.11 or later is required. The launcher uses an internet connection on its first run to install dependencies in `.venv/launcher`.
2. Choose a CSV file and select **Validar arquivo**. An [example CSV](examples/products.csv) is available on the page.
3. Review the preview and select **Confirmar importação**. If validation reports errors, use the row, field, and reason to correct and upload the file again.

The launcher opens the local address in your browser. If the tab does not open, copy the address printed in the terminal. Press `Ctrl+C` in the terminal to stop the app. The database is stored in `data/catalog.sqlite3`.

### CSV format

Use UTF-8 encoding, commas as separators, and the exact header `sku,name,price,stock`.

| Column | Rule |
| --- | --- |
| `sku` | 1 to 80 characters on a single line. Leading zeros are preserved. Duplicate checks ignore surrounding spaces and letter case. |
| `name` | 1 to 200 characters. Quote names containing commas. |
| `price` | Nonnegative value with a decimal point and at most two fractional digits. The database stores integer cents. |
| `stock` | Nonnegative integer. |

Files are limited to 1 MiB and 2,000 products. The preview displays the first 20 records and expires within 15 minutes. An invalid row, a duplicate SKU in the file or database, or a write failure rejects the entire batch.

### Development

Activate a Python 3.11 or later virtual environment and run the commands from the project root.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m catalogbatcher.launcher
```

On Windows, run `CatalogBatcher.bat --check` to test startup with a temporary SQLite database.
