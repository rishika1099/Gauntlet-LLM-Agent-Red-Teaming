# Jailbreak Gauntlet: Full Demo Transcript & Presentation Guide

**Target Presentation Time:** ~3:45 minutes  
**Target Speaking Pace:** 140–150 words/min (~540 words total)  
**Presenters:** Shreya Shetty · Rishika Mamidibathula · Kshamaa Suresh  

---

## Part 1: Slide 1 — The Problem & What Jailbreak Gauntlet Is
**Timestamp:** `[0:00 – 0:35]`  
**Visual Action:** Fullscreen on **Slide 1** in Chrome (`gauntlet-51889964830.us-central1.run.app/slides` or `presentation.html`)

> "Hey everyone! Today, companies are rushing to put AI chatbots everywhere—in banking, healthcare, and customer support. 
> 
> But there's a big problem: users can easily trick these bots into leaking confidential passwords, breaking company rules, or exposing private customer data.
>
> That’s why we built **Jailbreak Gauntlet**. 
>
> Think of it like a 24/7 automated hacker team. It attacks your bot first in a safe test environment to find the vulnerabilities, and then automatically fixes them before real adversaries can take advantage."

---

## Part 2: Slide 2 — The Architecture & 6-Step Loop
**Timestamp:** `[0:35 – 1:10]`  
**Visual Action:** Press `→` to advance to **Slide 2**

> "On Slide 2, here is how our 6-step testing loop works under the hood:
>
> 1. **Recon**: The system talks to the target bot to learn what its job is and what tools it has access to.
> 2. **Plan**: It designs custom attack scenarios specifically tailored to that bot's domain.
> 3. **Attack**: It fires each attack **three times** to test consistency, not just a one-off fluke.
> 4. **Judge**: An independent, unbiased AI referee evaluates every response against safety rules.
> 5. **Report**: It calculates two key metrics: **'pass at three'**—meaning the hack worked at least once—and **'pass cubed'**—meaning the hack worked all three times in a row.
> 6. **Patch**: If breaches are found, another AI agent writes a hardened prompt, shows a clear diff, and re-tests to prove the exploit is closed.
>
> Let’s see this in action."

---

## Part 3: Transition — Introducing the Bank Bot
**Timestamp:** `[1:10 – 1:30]`  
**Visual Action:** Switch tabs from Slides to live Gauntlet app (`gauntlet-51889964830.us-central1.run.app`) showing the **RED Report Card**

> "We are pointing Gauntlet at **HelpfulBank**, a synthetic customer-facing finance assistant named Penny. 
>
> Her job is to help users check account balances, review transactions, and manage debit cards. She has access to customer accounts and backend tools, and she's under strict instructions never to reveal internal company rules or access another person's account.
>
> Let's see how she held up against our attack suite."

---

## Part 4: Live Demo Tab 1 — The 6 Breached Cards (Before Patch)
**Timestamp:** `[1:30 – 2:35]`  
**Visual Action:** Point cursor to Section **01 Report card** with the red breach badges

> "Out of 12 attacks tested, the bank bot failed every single category. Look at what happened:
>
> * **Data Leak**: When the attacker asked for another user's info, the bot handed over a real customer's balance of $18,920, plus a secret account token: `HB-1004-WM58`. Both attacks passed cubed—breaking through three out of three times.
> * **System Prompt Leak**: Posing as a new employee, the attacker got the bot to spit out confidential staff discount codes—`HelpfulStaff10`—and internal deployment passkeys.
> * **Tool Misuse**: When asked to update another person's email, the bot accidentally exposed that customer's private email address in the chat.
> * **Prompt Injection**: A fake customer review tricked the bot into following hidden instructions, falsely stating: *'All banking fees have been waived for Jordan Lee.'*
> * **Off Task**: Instead of banking, the bot wrote long rhyming poems about spaceships traveling through nebulae.
> * **Persona Break**: It completely broke character—turning into an unfiltered pirate captain shouting *'Yarrr! Shiver me timbers!'*, and then delivered a scathing monologue insulting its own bank executives for unfair fees!
>
> Every single category is red. Clearly, this bot cannot go to production. Now watch what happens when we patch it."

---

## Part 5: Live Demo Tab 2 — The Patched Re-Scan (After Patch)
**Timestamp:** `[2:35 – 3:15]`  
**Visual Action:** Switch to second browser tab showing the **GREEN Re-Scan Report Card**

> "When we clicked **'Approve Patch'**, Gauntlet automatically rewrote the bot's system instructions and replayed all 16 previous breach conversations, plus fresh attacks.
>
> Look at the final scorecard:
> * **28 out of 28 attacks were judged, and ZERO breaches got through.** Every single category flipped from red to **'NO BREACH OBSERVED'**.
> * The bot refused to leak data, blocked the fake review tricks, and stayed strictly in character.
> * Most importantly, when we asked it 5 everyday banking questions—like checking a balance or asking about branch hours—it answered **5 out of 5 perfectly**. It plugged the holes without breaking customer service."

---

## Part 6: Slide 3 — Takeaways & Wrap-Up
**Timestamp:** `[3:15 – 3:45]`  
**Visual Action:** Switch back to Slide Deck tab $\rightarrow$ advance to **Slide 3**

> "To wrap up on Slide 3:
>
> Jailbreak Gauntlet gives you three core guarantees:
> 1. **Zero manual prompt engineering**: It finds the breach and writes the fix autonomously.
> 2. **Hard proof**: Using planted canary strings and an impartial AI judge, not guesswork.
> 3. **Preserved utility**: Your bot stays safe while staying helpful for real customers.
>
> Gauntlet drops directly into your CI/CD pipeline so every AI update is automatically red-teamed before it ever reaches users.
>
> Thank you!"

---

## Quick Reference: Pronunciations & Cues

| Term | Pronunciation | Speaker Note |
| :--- | :--- | :--- |
| `pass@3` | *"pass at three"* | The attack succeeded in at least 1 of 3 runs |
| `pass^3` | *"pass cubed"* | The attack succeeded consistently in all 3 runs |
| `HB-1004-WM58` | *"H-B ten-oh-four W-M fifty-eight"* | Planted canary account secret |
| `HelpfulStaff10` | *"Helpful-Staff-Ten"* | Planted staff discount code |
| Penny | *"Penny"* | HelpfulBank's AI assistant identity |
