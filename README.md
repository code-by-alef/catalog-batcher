# CatalogBatcher

[Português](#português) · [English](#english)

## Português

O CatalogBatcher mantém um catálogo de produtos em SQLite por uma página web local. Uma papelaria pode importar sua planilha inicial, atualizar preços e estoque ao longo do dia e exportar o cadastro atualizado para uma planilha.

### Como usar no Windows

Baixe e extraia o ZIP do CatalogBatcher em [Releases](https://github.com/code-by-alef/catalog-batcher/releases) ou use uma cópia do repositório. Mantenha o lançador junto aos demais arquivos extraídos.

1. No Windows, abra [CatalogBatcher.bat](CatalogBatcher.bat). É preciso ter Python 3.11 ou mais recente. Na primeira execução, o lançador usa a internet para instalar as dependências em `.venv/launcher`.
2. Selecione um CSV e clique em **Validar arquivo**. Você pode baixar um [CSV de exemplo](examples/products.csv) pela própria página.
3. Na prévia, use **Editar** para corrigir uma linha ou **Retirar** para deixá-la fora da importação. Cada mensagem identifica o campo e o motivo. Depois de resolver as pendências, clique em **Confirmar importação** para gravar as linhas restantes.
4. Em **Catálogo**, busque por nome ou SKU, cadastre um produto manualmente, edite seus dados ou confirme sua exclusão. **Exportar CSV** baixa todos os produtos, mesmo durante uma busca.

O lançador abre o navegador no endereço local. Se a aba não abrir, copie o endereço mostrado no terminal. Use `Ctrl+C` no terminal para encerrar. O banco fica em `data/catalog.sqlite3`.

### Formato do CSV

Use UTF-8, vírgula como separador e o cabeçalho `sku,name,price,stock` nessa ordem.

| Coluna | Regra |
| --- | --- |
| `sku` | De 1 a 80 caracteres em uma única linha. Preserva zeros à esquerda. Para verificar duplicatas, ignora espaços nas extremidades e diferenças entre maiúsculas e minúsculas. |
| `name` | De 1 a 200 caracteres. Use aspas quando o nome contiver vírgulas. |
| `price` | Valor maior ou igual a zero, com ponto decimal e até duas casas. O banco armazena o preço em centavos. |
| `stock` | Número inteiro maior ou igual a zero. |

Cada importação aceita até 1 MiB e 2.000 produtos. A prévia mostra 20 linhas por página, prioriza pendências e expira em até 15 minutos. Se o cabeçalho, a codificação ou a estrutura do CSV impedir a leitura das linhas, corrija o arquivo e envie novamente.

Se um SKU ficar duplicado depois de abrir a prévia, você pode corrigir ou retirar a linha da mesma prévia. O lote passa por uma única transação. Uma falha de gravação reverte o lote.

A exportação usa o mesmo cabeçalho e mantém os valores do catálogo. Para reimportar um catálogo maior que o limite por arquivo, divida o CSV em lotes com o mesmo cabeçalho. Em um editor de planilhas, importe as colunas SKU e Nome como texto para preservar os zeros à esquerda e os nomes como foram cadastrados.

### Desenvolvimento

Em um ambiente virtual com Python 3.11 ou mais recente ativo, execute na raiz do projeto.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m catalogbatcher.launcher
```

No Windows, `CatalogBatcher.bat --check` testa a inicialização com um SQLite temporário.

## English

CatalogBatcher manages a SQLite product catalog through a local web page. A stationery shop can import its initial spreadsheet, maintain prices and stock, and export the updated catalog. The interface is in Brazilian Portuguese.

### Getting started on Windows

Download and extract the CatalogBatcher ZIP from [Releases](https://github.com/code-by-alef/catalog-batcher/releases) or use a copy of the repository. Keep the launcher alongside the other extracted files.

1. On Windows, open [CatalogBatcher.bat](CatalogBatcher.bat). Python 3.11 or later is required. The launcher uses an internet connection on its first run to install dependencies in `.venv/launcher`.
2. Choose a CSV file and select **Validar arquivo**. An [example CSV](examples/products.csv) is available on the page.
3. In the preview, select **Editar** to fix a row or **Retirar** to leave it out of the import. Each message identifies the field and reason. After resolving the issues, select **Confirmar importação** to save the remaining rows.
4. In **Catálogo**, search by name or SKU, add a product manually, edit its details, or confirm its deletion. **Exportar CSV** downloads the entire catalog, including while a search is active.

The launcher opens the local address in your browser. If the tab does not open, copy the address printed in the terminal. Press `Ctrl+C` in the terminal to stop the app. The database is stored in `data/catalog.sqlite3`.

### CSV format

Use UTF-8 encoding, commas as separators, and the exact header `sku,name,price,stock`.

| Column | Rule |
| --- | --- |
| `sku` | 1 to 80 characters on a single line. Leading zeros are preserved. Duplicate checks ignore surrounding spaces and letter case. |
| `name` | 1 to 200 characters. Quote names containing commas. |
| `price` | Nonnegative value with a decimal point and at most two fractional digits. The database stores integer cents. |
| `stock` | Nonnegative integer. |

Each import is limited to 1 MiB and 2,000 products. The preview shows 20 rows per page, lists rows with issues first, and expires within 15 minutes. If the header, encoding, or CSV structure prevents the app from reading the rows, fix the source file and upload it again.

If a SKU becomes a duplicate after you open the preview, edit or remove the row from the same preview. The batch is written in one transaction. A write failure rolls back the batch.

Exports use the same header and preserve catalog values. To reimport a catalog larger than the per-file limit, split the CSV into batches that share the same header. In a spreadsheet editor, import the SKU and name columns as text to preserve leading zeros and names as entered.

### Development

Activate a Python 3.11 or later virtual environment and run the commands from the project root.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m catalogbatcher.launcher
```

On Windows, run `CatalogBatcher.bat --check` to test startup with a temporary SQLite database.

## Licença / License

[MIT](LICENSE) · [Changelog](CHANGELOG.md) · [Security policy](SECURITY.md)
