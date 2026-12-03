@extensions_suite @stock_market
Feature: Stock Market desktop watchlist
  The configured watchlist and desktop card remain usable independently of live
  Yahoo Finance availability, and exercise successful quotes, partial responses,
  endpoint failures, cache fallback, and delayed-request cancellation against
  the guest's deterministic HTTPS price fixtures.

  Background:
    Given Hive extension "stock-market" is installed
    And Stock Market is disabled for configuration
    And the Stock Market language setting is "en"
    And the Stock Market position settings are left 24 and top 48

  Scenario: The configured watchlist renders only the selected symbols in order
    Given the Stock Market watchlist contains these symbols:
      | symbol  |
      | BTC-USD |
      | ^GSPC   |
      | MBB.VN  |
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market displays these labels:
      | style_class  | text              |
      | stocks-title | FINANCIAL MARKETS |
    And Stock Market shows exactly 3 watchlist rows in this order:
      | symbol  |
      | BTC-USD |
      | ^GSPC   |
      | MBB.VN  |

  Scenario: The language setting switches English and Vietnamese rendered labels
    Given the Stock Market watchlist is empty
    When I enable the selected Hive extension
    Then Stock Market displays these labels:
      | style_class     | text                                     |
      | stocks-title    | FINANCIAL MARKETS                        |
      | stocks-subtitle | Yahoo Finance                            |
      | stocks-subtitle | Updated: --:--                           |
      | stocks-subtitle | No price data. Add symbols in Preferences. |
    When the Stock Market language setting is "vi"
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market displays these labels:
      | style_class     | text                                            |
      | stocks-title    | THỊ TRƯỜNG TÀI CHÍNH                            |
      | stocks-subtitle | Yahoo Finance                                   |
      | stocks-subtitle | Cập nhật: --:--                                  |
      | stocks-subtitle | Chưa có dữ liệu giá. Thêm mã trong Tùy chọn.      |
    When the Stock Market language setting is "en"
    Then Stock Market displays these labels:
      | style_class     | text                                      |
      | stocks-title    | FINANCIAL MARKETS                         |
      | stocks-subtitle | Yahoo Finance                             |
      | stocks-subtitle | Updated: --:--                            |
      | stocks-subtitle | No price data. Add symbols in Preferences. |

  Scenario: Position settings move the rendered card without restarting it
    Given the Stock Market watchlist is empty
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And the Stock Market card is left 24 and top 48 from the primary monitor origin
    When the Stock Market position settings are left 72 and top 96
    Then the Stock Market card is left 72 and top 96 from the primary monitor origin
    And exactly one Stock Market card is mapped on the desktop
    And Stock Market displays these labels:
      | style_class  | text              |
      | stocks-title | FINANCIAL MARKETS |

  Scenario: Disable removes the card and reenable restores exactly one card
    Given the Stock Market watchlist is empty
    And the Stock Market language setting is "vi"
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market displays these labels:
      | style_class  | text                 |
      | stocks-title | THỊ TRƯỜNG TÀI CHÍNH |
    When I disable the selected Hive extension
    Then no Stock Market card remains in the Shell actor tree
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And the Stock Market card is left 24 and top 48 from the primary monitor origin
    And Stock Market displays these labels:
      | style_class     | text                                       |
      | stocks-title    | THỊ TRƯỜNG TÀI CHÍNH                       |
      | stocks-subtitle | Yahoo Finance                              |
      | stocks-subtitle | Cập nhật: --:--                             |
      | stocks-subtitle | Chưa có dữ liệu giá. Thêm mã trong Tùy chọn. |

  Scenario: Stock Market helper nonzero-exit path surfaces a real warning and cleans up on disable
    Given the Stock Market Python helper is replaced with a nonzero-exit stub
    And the Stock Market watchlist contains these symbols:
      | symbol  |
      | BTC-USD |
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market displays these labels:
      | style_class     | text                                                   |
      | stocks-title    | FINANCIAL MARKETS                                     |
      | stocks-error    | Could not update prices. Will retry automatically.    |
    And no Stock Market helper or curl child process remains for the candidate
    When I disable the selected Hive extension
    Then no Stock Market card remains in the Shell actor tree
    And no Stock Market helper or curl child process remains for the candidate

  Scenario: Stock Market renders deterministic fixture quotes without an error banner
    Given the price fixture scenario "stock-market/success" is selected
    And the Stock Market quote cache is cleared
    And the Stock Market watchlist contains these symbols:
      | symbol  |
      | BTC-USD |
      | ^GSPC   |
      | MBB.VN  |
      | VCB.VN  |
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market shows these rendered watchlist rows:
      | symbol  | price     | change  | pct      |
      | BTC-USD | 12,345.67 | +123.45 | +1.01% ▲ |
      | ^GSPC   | 5,432.10  | +21.09  | +0.39% ▲ |
      | MBB.VN  | 23,450    | +150    | +0.64% ▲ |
      | VCB.VN  | 91,200    | -300    | -0.33% ▼ |
    And Stock Market shows an updated timestamp
    And Stock Market shows no error banner
    And the price fixture server served these requests:
      | host                     | path              | status |
      | fc.yahoo.com             | /                 | 404    |
      | query1.finance.yahoo.com | /v1/test/getcrumb | 200    |
      | query1.finance.yahoo.com | /v7/finance/quote | 200    |
    And no Stock Market helper or curl child process remains for the candidate

  Scenario: Stock Market shows live quotes and a partial warning when one symbol is omitted
    Given the price fixture scenario "stock-market/partial" is selected
    And the Stock Market quote cache is cleared
    And the Stock Market watchlist contains these symbols:
      | symbol  |
      | BTC-USD |
      | ^GSPC   |
      | MBB.VN  |
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market shows these rendered watchlist rows:
      | symbol  | price     | change  | pct      |
      | BTC-USD | 12,345.67 | +123.45 | +1.01% ▲ |
      | ^GSPC   | 5,432.10  | +21.09  | +0.39% ▲ |
      | MBB.VN  | —         | —       | —        |
    And Stock Market shows an updated timestamp
    And Stock Market displays these labels:
      | style_class  | text                               |
      | stocks-error | Some symbols could not be updated. |
    And the price fixture server served these requests:
      | host                     | path              | status |
      | fc.yahoo.com             | /                 | 404    |
      | query1.finance.yahoo.com | /v1/test/getcrumb | 200    |
      | query1.finance.yahoo.com | /v7/finance/quote | 200    |
    And no Stock Market helper or curl child process remains for the candidate

  Scenario: Stock Market shows cold-outage placeholders and warning when the quote endpoint returns HTTP 500
    Given the price fixture scenario "stock-market/failure" is selected
    And the Stock Market quote cache is cleared
    And the Stock Market watchlist contains these symbols:
      | symbol  |
      | BTC-USD |
      | ^GSPC   |
      | MBB.VN  |
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market displays these labels:
      | style_class     | text                                      |
      | stocks-title    | FINANCIAL MARKETS                         |
      | stocks-subtitle | Yahoo Finance                             |
      | stocks-subtitle | Updated: --:--                            |
      | stocks-error    | No Yahoo data yet; retrying automatically. |
    And Stock Market shows these rendered watchlist rows:
      | symbol  | price | change | pct |
      | BTC-USD | —     | —      | —   |
      | ^GSPC   | —     | —      | —   |
      | MBB.VN  | —     | —      | —   |
    And the price fixture server served these requests:
      | host                     | path              | status |
      | fc.yahoo.com             | /                 | 404    |
      | query1.finance.yahoo.com | /v1/test/getcrumb | 200    |
      | query1.finance.yahoo.com | /v7/finance/quote | 500    |
    And no Stock Market helper or curl child process remains for the candidate

  Scenario: Stock Market falls back to cached fixture prices when a later quote request fails
    Given the price fixture scenario "stock-market/success" is selected
    And the Stock Market quote cache is cleared
    And the Stock Market watchlist contains these symbols:
      | symbol  |
      | BTC-USD |
      | ^GSPC   |
      | MBB.VN  |
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market shows these rendered watchlist rows:
      | symbol  | price     | change  | pct      |
      | BTC-USD | 12,345.67 | +123.45 | +1.01% ▲ |
      | ^GSPC   | 5,432.10  | +21.09  | +0.39% ▲ |
      | MBB.VN  | 23,450    | +150    | +0.64% ▲ |
    When I disable the selected Hive extension
    Then no Stock Market card remains in the Shell actor tree
    When I select the price fixture scenario "stock-market/failure"
    And I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And Stock Market displays these labels:
      | style_class  | text                                   |
      | stocks-error | Update failed; showing cached prices. |
    And Stock Market shows these rendered watchlist rows:
      | symbol  | price     | change  | pct      |
      | BTC-USD | 12,345.67 | +123.45 | +1.01% ▲ |
      | ^GSPC   | 5,432.10  | +21.09  | +0.39% ▲ |
      | MBB.VN  | 23,450    | +150    | +0.64% ▲ |
    And the price fixture server served these requests:
      | host                     | path              | status |
      | fc.yahoo.com             | /                 | 404    |
      | query1.finance.yahoo.com | /v1/test/getcrumb | 200    |
      | query1.finance.yahoo.com | /v7/finance/quote | 500    |
    And no Stock Market helper or curl child process remains for the candidate

  Scenario: Disabling Stock Market cancels an in-flight delayed quote request
    Given the price fixture scenario "stock-market/delayed" is selected
    And the Stock Market quote cache is cleared
    And the Stock Market watchlist contains these symbols:
      | symbol  |
      | BTC-USD |
      | ^GSPC   |
      | MBB.VN  |
    When I enable the selected Hive extension
    Then exactly one Stock Market card is mapped on the desktop
    And the price fixture server receives a pending request for "query1.finance.yahoo.com" "/v7/finance/quote"
    When I disable the selected Hive extension
    Then no Stock Market card remains in the Shell actor tree
    And no Stock Market helper process remains for the candidate
    And the price fixture server records "client-closed" for "query1.finance.yahoo.com" "/v7/finance/quote" within 15 seconds
    And no Stock Market helper or curl child process remains after teardown
