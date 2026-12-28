<!-- devloop: 0.242.0 508737215 -->
# Coding rules

The rules of this project beyond what a tool enforces.

- A test's data is chosen so that the wrong behaviour gives another result than the right one: form fields hold values other than their defaults, titles sort differently from their dates, and a month rhythm does not start on a month end. Otherwise the test stays green when its condition falls away.
- A stored field that a change of an entry makes meaningless is cleared by that change.
