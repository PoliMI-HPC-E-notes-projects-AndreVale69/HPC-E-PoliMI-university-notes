<h1>CHANGELOG</h1>

<h2>Table of Contents</h2>

- [v0.2.0](#v020)
- [v0.1.0](#v010)

---------------------

### v0.2.0

- add `REST Architectural Style`
  - add `Introduction, motivation and goals of REST`
  - add `REST architectural constraints`
    - explain the client-server, stateless interactions, cacheability, layered system, code on demand, and uniform interface constraints
    - add figures comparing stateful with stateless interactions, and the same requests without and with a cache
    - add figures on layers hidden behind the interface, and on one uniform interface replacing service-specific mechanisms
    - add HTTP syntax highlighting for the request and response examples
  - add `Uniform interface constraints`
    - explain identification of resources, manipulation through representations, self-descriptive messages, and HATEOAS
    - add HTTP and JSON examples, including content negotiation and hypermedia links
    - explain the origin of the name Representational State Transfer
    - add figures on different representations of the same resource, and on transferring state between client and server
    - add JSON syntax highlighting, and highlight the `Vary` HTTP header
    - add a takeaways box summarizing REST, its six constraints, and the uniform interface
    - add figures placing the six constraints along the path of one request, and answering the four uniform interface questions with one exchange
- add `Modeling`
  - add `Software Architecture and Middleware`
    - add a Network Operating System example and revise the architecture diagrams to show how middleware builds on the socket API
    - compare hardware, NOS, and middleware in a table of communication abstraction levels
    - clarify business-unaware middleware and the three functional service categories
    - expand special application services with cross-domain transaction examples and illustrative Python code
    - explain naming, security, and failure handling through practical examples and their relationship to distribution transparency
    - improve diagram sizing, figure references, captions, and example box titles
  - add `Client-Server and Multi-Tier Architectures`
    - add an online-banking figure comparing an architectural style with a run-time architecture
    - rewrite the separation of application responsibilities, distinguishing them from tiers, and add a figure mapping presentation, business logic, and storage onto one, two, and three tiers
    - add a figure on the advantages and trade-offs of the three-tier architecture
    - present the client-server strengths and limitations as lists
    - streamline the N-tier introduction, figure, and caption, and adjust diagram sizing and page layout
  - add `Service-Oriented Architecture (SOA)`
    - add a figure on loose coupling, showing a service implementation replaced behind a stable public contract
    - add a figure on service discovery, showing a consumer switching to a compatible provider and what SOA does not guarantee
    - redesign the WSDL, SOAP, and UDDI figure around the question each standard answers for the consumer
    - streamline the service discovery benefits and adjust the page layout
  - add `Peer-to-Peer Architecture`
    - explain the scalability and fault tolerance limitations of client-server, with a figure and a file distribution example
    - explain peers as both consumers and providers, and add a figure comparing client-server with peer-to-peer
    - distinguish physical, logical, underlying, and overlay networks, and add a resource discovery example with a figure
    - explain which resources peers can share, and add a file pieces example comparing the uploads of the source and of the peers
    - explain why the resources at the edges of the network matter, and the potential aggregate upload capacity
    - add a figure on resource discovery, churn, trust, and availability problems
    - add a figure comparing fully decentralized with hybrid P2P, including a central server failure
    - add a takeaways box summarizing the architecture
  - add `Object-Oriented Architecture`
    - explain how distributed objects expose methods through interfaces and communicate through remote invocation
    - cover proxies, stubs, marshalling, and the role of middleware in making remote calls appear local
  - add `Event-Based Architecture`
    - distinguish events from notifications and compare polling with notification
    - explain publish/subscribe roles, topic-based and content-based subscriptions, and event-driven order processing
    - illustrate communication properties, work queues, and space, synchronization, and time decoupling
    - compare publish/subscribe with data-centered architectures and discuss delivery and infrastructure trade-offs
    - add diagrams, examples, and a takeaways box
  - add `Mobile Code Architecture`
    - explain moving computation to data and the roles of code, resources, and computational components
    - compare client-server, remote evaluation, code on demand, and mobile agents with examples and diagrams
    - distinguish strong and weak mobility and explain the challenges of transferring execution state
    - discuss flexibility, data transfer costs, and security risks for hosts and mobile code
    - add a comparison table and a takeaways box
  - add `Interaction Model`
    - define distributed algorithms, and show how the order of the messages can change their result
    - explain process execution speed, communication delay, and clock drift, and distinguish clock drift, drift rate, and skew
    - compare synchronous with asynchronous systems, and introduce partial synchrony
    - explain why a solution for asynchronous systems also works in synchronous ones, but not the opposite
    - add the Pepperland example, separating the agreement on who leads from charging together, with a numerical example of the best and worst case
    - add figures, comparison tables, and a takeaways box
  - add `Failure Model`
    - distinguish omission, Byzantine, and timing failures in processes and channels, and compare crash with fail-stop
    - explain the Byzantine Generals Problem, the origin of its name, and why it is a failure model
    - explain failure detection with heartbeats and timeouts, and why it is only a suspicion in asynchronous systems
    - add the Two Generals Problem, with a proof by contradiction that it is unsolvable
    - introduce the consensus problem and its agreement, validity, and termination properties
    - explain the FLP impossibility theorem, its intuition, and how it differs from the Two Generals Problem
    - discuss how real systems reach consensus by changing the assumptions or reducing the guarantees, with a majority quorum example
    - add figures, examples, and a takeaways box
  - add a proof box style
  - disable `hypcap` for the WSDL, SOAP, and UDDI figure to resolve a caption warning
- reformat the LaTeX sources and rebuild the notes PDF

---------------------

### v0.1.0

- add `CHANGELOG.md` and `README.md`
- add `Introduction`
  - add `Why Distributed Systems?`
    - add `Motivation: Why Distributed Systems?`
    - add `Why Distribute a System?`
    - add `Why Distributed Systems Are Special`
  - add `What is a Distributed System?`
  - add `Middleware`
  - add `Fundamental Properties`
  - add `Main Challenges`
  - add `Transparency`
