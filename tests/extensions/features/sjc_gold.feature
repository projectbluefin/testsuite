@extensions_suite @sjc_gold
Feature: SJC Gold desktop card
  The SJC Gold card displays its fixed labels and position preferences without
  external price traffic, and exercises successful quotes, partial market data,
  endpoint failures, and delayed-request cancellation against the guest's
  deterministic HTTPS price fixtures.

  Background:
    Given Hive extension "sjc-gold" is installed

  Scenario: Enabling SJC Gold renders its card and fixed price labels
    When I enable the selected Hive extension
    Then exactly one SJC Gold desktop card is mapped and allocated
    And the SJC Gold header reads "GIÁ VÀNG SJC"
    And the SJC Gold price labels are rendered:
      | text    |
      | MUA VÀO |
      | BÁN RA  |

  Scenario: Left and top preferences move the rendered card independently
    When I set the SJC Gold "left" preference to 20
    And I set the SJC Gold "top" preference to 30
    And I enable the selected Hive extension
    Then the SJC Gold card is rendered at left 20 and top 30 on the primary monitor
    When I set the SJC Gold "left" preference to 80
    Then the SJC Gold card is rendered at left 80 and top 30 on the primary monitor
    When I set the SJC Gold "top" preference to 60
    Then the SJC Gold card is rendered at left 80 and top 60 on the primary monitor

  Scenario: Disabling removes the card and reenabling creates one rendered card
    When I enable the selected Hive extension
    Then exactly one SJC Gold desktop card is mapped and allocated
    When I disable the selected Hive extension
    Then no SJC Gold desktop card remains in the Shell actor tree
    When I enable the selected Hive extension
    Then exactly one SJC Gold desktop card is mapped and allocated
    And the SJC Gold header reads "GIÁ VÀNG SJC"
    And the SJC Gold price labels are rendered:
      | text    |
      | MUA VÀO |
      | BÁN RA  |

  Scenario: Missing curl_cffi dependency surfaces an actionable error and cleans up on disable
    Given the SJC Gold Python helper is replaced with a missing curl_cffi stub
    When I enable the selected Hive extension
    Then exactly one SJC Gold desktop card is mapped and allocated
    And the SJC Gold card renders the actionable missing-curl_cffi error text
    And no SJC Gold helper or python child process remains for the candidate
    When I disable the selected Hive extension
    Then no SJC Gold desktop card remains in the Shell actor tree
    And no SJC Gold helper or python child process remains for the candidate

  Scenario: SJC Gold renders deterministic buy, sell, and international fixture quotes
    Given the price fixture scenario "sjc-gold/success" is selected
    When I enable the selected Hive extension
    Then exactly one SJC Gold desktop card is mapped and allocated
    And the SJC Gold product title reads "Vàng SJC 1L, 10L, 1KG (VND/lượng)" and the timestamp is updated
    And the SJC Gold buy price is "123.450.000" and sell price is "125.670.000"
    And the SJC Gold footer values are rendered:
      | caption                                | value       |
      | Chênh lệch bán - mua:                  | 2.220.000   |
      | Giá quốc tế quy đổi (chưa thuế phí):   | 71.923.325  |
      | Chênh lệch giá bán SJC - giá quốc tế:  | +53.746.675 |
    And the SJC Gold market row reads "XAU/USD: 2.345,67" and "USD/VND: 25.432"
    And the SJC Gold card shows no error or warning banner
    And the price fixture server served these requests:
      | host                      | path                                   | status |
      | sjc.com.vn                | /GoldPrice/Services/PriceService.ashx  | 200    |
      | xaus.com                  | /api/v1/spot                           | 200    |
      | portal.vietcombank.com.vn | /Usercontrols/TVPortal.TyGia/pXML.aspx | 200    |
    And no SJC Gold helper or python child process remains for the candidate

  Scenario: SJC Gold keeps domestic prices and shows a partial warning when spot price fails
    Given the price fixture scenario "sjc-gold/partial" is selected
    When I enable the selected Hive extension
    Then exactly one SJC Gold desktop card is mapped and allocated
    And the SJC Gold buy price is "123.450.000" and sell price is "125.670.000"
    And the SJC Gold footer values are rendered:
      | caption                                | value     |
      | Chênh lệch bán - mua:                  | 2.220.000 |
      | Giá quốc tế quy đổi (chưa thuế phí):   | —         |
      | Chênh lệch giá bán SJC - giá quốc tế:  | —         |
    And the SJC Gold market row reads "XAU/USD: —" and "USD/VND: 25.432"
    And the SJC Gold card shows a "sjc-warning-text" banner containing:
      | text                            |
      | Một phần dữ liệu thị trường lỗi |
      | XAU/USD                         |
      | 503                             |
    And the price fixture server served these requests:
      | host                      | path                                   | status |
      | sjc.com.vn                | /GoldPrice/Services/PriceService.ashx  | 200    |
      | xaus.com                  | /api/v1/spot                           | 503    |
      | portal.vietcombank.com.vn | /Usercontrols/TVPortal.TyGia/pXML.aspx | 200    |
    And no SJC Gold helper or python child process remains for the candidate

  Scenario: SJC Gold surfaces an error banner when the SJC price endpoint returns HTTP 500
    Given the price fixture scenario "sjc-gold/failure" is selected
    When I enable the selected Hive extension
    Then exactly one SJC Gold desktop card is mapped and allocated
    And the SJC Gold card shows a "sjc-error-text" banner containing:
      | text                 |
      | Không cập nhật được  |
      | Lấy dữ liệu thất bại |
      | 500                  |
    And the SJC Gold buy price is "—" and sell price is "—"
    And the price fixture server served these requests:
      | host       | path                                  | status |
      | sjc.com.vn | /GoldPrice/Services/PriceService.ashx | 500    |
    And no SJC Gold helper or python child process remains for the candidate

  Scenario: Disabling SJC Gold cancels an in-flight delayed price request
    Given the price fixture scenario "sjc-gold/delayed" is selected
    When I enable the selected Hive extension
    Then exactly one SJC Gold desktop card is mapped and allocated
    And the price fixture server receives a pending request for "sjc.com.vn" "/GoldPrice/Services/PriceService.ashx"
    When I disable the selected Hive extension
    Then no SJC Gold desktop card remains in the Shell actor tree
    And the price fixture server records "client-closed" for "sjc.com.vn" "/GoldPrice/Services/PriceService.ashx" within 9 seconds
    And no SJC Gold helper or python child process remains for the candidate
