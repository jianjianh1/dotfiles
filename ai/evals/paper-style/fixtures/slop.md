In today's rapidly evolving landscape, high-performance computing plays a pivotal role in scientific discovery — and compilers are no exception. Our novel framework leverages a robust cost model to seamlessly optimize tensor contractions, paving the way for future work. It is not just faster, but also more general. Why does this matter? Data movement dominates execution time. The bottleneck is not compute but memory. The cost is not a function of memory but a function of bandwidth. Moreover, the approach is simple. Furthermore, it scales to 64 nodes. In summary, our results underscore the crucial importance of locality.

- **Speed:** up to 3.1x faster than TACO.
- **Generality:** handles mixed sparse and dense operands.
