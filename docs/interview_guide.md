# Explaining this project

Say these in your own words. If you can't explain a line, open the file next to it before the interview.

## In 30 seconds

"When a business pays a supplier, it pays GST on top and expects to claim that GST back. If the supplier never reports the invoice, the business loses the GST. PakkaPay checks the government's record before the payment goes out. It pays for the goods and holds only the GST that is at risk. Rules decide most of it, an AI suggests answers for the few they can't, code checks the AI, and a person approves every payment."

## Words you must know

| Word | Plain meaning |
|---|---|
| Input tax credit | GST you paid on purchases, taken off the GST you owe |
| GSTR-1 | The supplier's list of sales. Your invoice should be in it |
| GSTR-2B | Your monthly statement, built from your suppliers' GSTR-1s |
| GSTR-3B | The return with which the supplier actually pays the tax |
| Idempotency key | A label on a payment. Send the same label twice and only one payment happens |
| Held-out batch | Test data kept locked away until the end, so the score is honest |
| Hash chain | Each log entry carries a fingerprint of the one before, so a changed entry shows |

## Follow one invoice through the code

| Step | Where |
|---|---|
| 1. Look for the invoice in GSTR-2B by supplier and number | `matcher/match.py` |
| 2. If rules can't settle it, the AI may look and suggest | `agent/resolver.py` |
| 3. Code re-checks everything the AI claimed | `verifier/checks.py` |
| 4. Turn the finding into pay, hold, block or ask | `policy/actions.py` |
| 5. Apply the money limits | `policy/bounds.py` |
| 6. Wait for a person | `approval/queue.py` |
| 7. Pay once, even if the bank goes quiet | `payouts/executor.py` |

## Likely questions

**Why not let the AI do all of it?**
Rules are free, instant and always give the same answer. In my tests, giving the AI more work made the score worse. So it now sees only what the rules can't settle.

**Then is the AI worth having?**
On the two practice batches it settled one more invoice in 200 each time. That is small, and I say so. The useful part is the checking around it.

**What if someone hides an instruction for the AI inside an invoice?**
The AI has three tools and all of them only read. It can't approve or pay. Whatever it answers must match the records, and then a person still approves.

**The bank didn't reply. Did the payment go?**
You can't know, so "no answer" is not "failed". I save the intent before calling. Next time I look the payment up by its key before sending again. I crashed it in 100 test runs and nothing was paid twice.

**Can a buyer legally hold the GST?**
The law gives the buyer no such right. It needs a clause in the supplier contract. This is a demo, not tax advice.

**How do you know your numbers aren't lucky?**
I tuned on batches 1 and 2, froze every setting, and scored batch 3 once. It got 198 of 200 right. One slipped through: ₹8,834 of GST was released too early.

**So did the AI help?**
On the final test, no. Rules alone also got 198 and released nothing wrongly. The AI saved one invoice from a person, and got that one wrong: the supplier charges the same price every time, and it matched the bill to a different delivery. Everything it quoted was true, so my checks passed it. My tests for the checks had no such case. I had fixed the same mistake in the rules earlier and not carried it over. Now a different number needs the same date to count as a typo. Scored again, the early release is ₹0, but I had seen the mistake by then, so I quote the first score.

**Does it work on real data?**
It can load a purchase list and a GSTR-2B file. I built that from public documentation and tested it on files I made. I have not had a real portal file to try.

**Isn't this just ClearTax or RazorpayX?**
Holding GST is not my idea, and theirs are real products with real payments. What I focused on is the proof beside each payment, and measuring how often it is right.

**Tell me about a bug you found.**
Choose one you can explain without notes:
- If an invoice has a credit note *and* its supplier hasn't filed GSTR-3B, the rules look at the filing first and pay the full goods value. I found it after freezing the settings, so I wrote it down and left it for the final test, because changing it would have spoiled the test. Then I fixed it: a credit note now goes to a person first.
- My GSTR-2B reader saved a blank HSN code and then couldn't read its own file back. A test that saved and reloaded the data caught it.

**What would you do next?**
Try one friendly business's real file, connect RazorpayX test mode, re-check held GST against a real later GSTR-2B, then PDF reading.

**Did you use AI to build it?**
Yes, say so plainly. Then show that you understand it: open any file above and explain it.

## Before the interview

- Run the demo twice and approve one payment above ₹5 lakh with both people.
- Change one rule in `policy/actions.py`, run the tests, see what fails, and change it back.
- Practise the 30-second answer aloud until you don't need this page.
