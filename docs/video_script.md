# 5-minute video script

Words are about 600, a calm 5 minutes. **Say it in your own words.** The scores come from the final test in `eval/report_final.md`.

Before recording: `uv run invoiceguard demo`, open http://127.0.0.1:8000, and close other tabs.

## 0:00 to 0:40, the problem
*Show: the sign-in page.*

"Say you buy goods for one lakh rupees and pay eighteen thousand GST on top. You expect to claim that eighteen thousand back. But if your supplier never reports the invoice, you lose it, and you have already paid. PakkaPay checks before the money goes. It pays for the goods, and holds only the GST that is at risk."

## 0:40 to 1:40, the result
*Sign in as Asha Rao. Show: Overview.*

"This is a made-up company with 200 invoices. PakkaPay is holding two lakh sixty-one thousand rupees of GST on 30 of them. It stopped 24 more: duplicates, wrong GST numbers, credit notes, and four with no safe answer. Everything else is ready for a person to approve."

## 1:40 to 2:50, one payment and the AI
*Open Payments, choose GST held, and search ASW00292.*

"Here are our books next to the government's record. Plain rules couldn't settle this one, so the AI was asked. This is its exact answer, and these are the code checks it had to pass. The AI can't pay or approve anything. It only suggests."

*Choose Stopped, and search ASW00304.*

"And here the code refused the AI, so a person decides."

## 2:50 to 3:40, the safeguards
*Sort by Largest first. Approve once, then try again.*

"Above five lakh, two people must approve. I can't do it twice." *(Sign out, sign in as Vikram, approve.)* "Then a separate program pays, and checks every limit again. I crashed it on purpose in 100 runs. No invoice was paid twice."

## 3:40 to 4:10, a month later
*Choose batch "1, follow-up 1".*

"Next month it looks again. Some suppliers fixed their filings, so one lakh thirty-four thousand is now safe to pay. The rest stays held."

## 4:10 to 5:00, honest results
*Show: `eval/report_final.md`.*

"I kept one batch of 200 locked away and scored it once. Rules alone got 198 right. With the AI and the checks, also 198, but one slipped through: eight thousand eight hundred rupees of GST released too early. The AI matched a look-alike bill from a supplier who charges the same price every time, and my checks missed it. So on this test the rules did the work and the AI did not help. I have fixed that check since, but this is the score that counts, because the test was still unseen.

Holding GST is not my invention; ClearTax offers it. What I built is the proof beside every payment. It runs on made-up data, and RazorpayX has not been tried live yet. Thank you."

# Questions to be ready for

| They may ask | A short answer |
|---|---|
| Why use AI if rules settle almost everything? | Rules can't settle a badly typed invoice number safely. The AI sees only those few. In the final test it did not earn its place, and I say so |
| What if the AI is confidently wrong? | It happened once in the final test. Every value it named was true, but it was the wrong bill. Same-price suppliers need their own check |
| How do you never pay twice? | Each payment has its own key. After a timeout I look the key up before sending again |
| What was hardest? | Pick a real one: "No answer from the bank" does not mean "failed" |
| What would you do with three months? | Try a real GSTR-2B file, RazorpayX live, PDF reading, then one friendly business to test with |
| What is weak here? | Made-up data that I designed myself. Real invoices will be messier |
