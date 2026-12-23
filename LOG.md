# September 7th:
I want to work on improving the classification between chewing and swallowing. The other three (null/speak/cough), which I have grouped together, are doing fine.

![alt text](images/image.png)
![alt text](images/image-1.png)

Looking at the graphs of chewing vs swallowing, I see something I had not earlier. Initially, I had thought that only the swallow phase had a sharp spike, but as you can see in the second graph, the chewing phase also has a sharp spike at the start. My new approach is going to focus on retrospective analysis. I will start by showing that a swallow's sharp spike often has a small chew spike preceding it.

# December 22nd:

Today I switched to an event-based classifier rather than window-based. What this means is that the model now checks if it flagged a swallow *during* a swallow, not exactly for the period when it happened. So if the swallow actually ocurred between 2-4 seconds, the model calls a success if it flagged a swallow at 3 seconds. The old model would only call a success if it flagged 2-4 as a whole as a swallow. 