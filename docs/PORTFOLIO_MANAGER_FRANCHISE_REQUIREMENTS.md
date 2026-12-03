Update the Portfolio Manager overhaul requirements with the following architectural changes. These requirements supersede conflicting terminology, hierarchy, creation and completion rules in the original overhaul prompt. All other original requirements remain in force.

# 1. Rename Ongoing Account to Franchise

Replace the primary record type previously called Ongoing Account with Franchise.

The three primary user-facing record types are now:

- Franchise — an ongoing income operation or continuously managed entity.
- Project — finite work with a defined objective, due date, progress and completion criteria.
- Finished Project — a retained record of verified completed standalone work.

A Franchise may represent an online channel, content brand, freelancing operation, employment arrangement, investment portfolio, software business or any other ongoing income source.

The term Franchise is an internal Portfolio Manager organizational concept and does not imply a legally franchised business.

Update all relevant UI labels, record schemas, research prompts, management prompts, documentation, filters, icons, workflows and tests.

Migrate any existing Ongoing Account records without losing their identities, data, conversations, history or associated projects.

# 2. Unlimited mixed nesting

Remove restrictions that prevent franchises from containing other franchises or projects from containing franchises.

The hierarchy must support:

- Niche → Franchise
- Niche → Project
- Subniche → Franchise
- Subniche → Project
- Franchise → Subfranchise
- Franchise → Subproject
- Project → Subproject
- Project → Subfranchise

Subfranchises and subprojects are ordinary Franchise and Project records with a parent relationship, not additional record types.

Any Franchise or active Project may contain multiple Franchises and Projects simultaneously.

Nesting must continue indefinitely in either combination, without an artificial application-level depth limit.

For example:

Niche
    Subniche
        Franchise
            Subfranchise
                Subproject
                    Subproject
                        Subfranchise
                            Subproject
                                Subfranchise

Use stable record IDs and explicit parent relationships. Do not rely exclusively on increasingly long physical filesystem paths, which could encounter Windows path-length restrictions.

Use iterative hierarchy traversal where appropriate. Prevent circular relationships, invalid parent references, duplicate IDs, orphaned records and accidental cross-record deletion.

Keep the niche structure shallow. Unlimited nesting applies to Franchises and Projects, not unnecessary additional niche folders.

# 3. Context-sensitive creation controls

When a niche or subniche is selected, display:

- Create Project
- Create Franchise
- Research

Create Project creates a standalone project that does not belong to a franchise.

Create Franchise creates a new ongoing franchise within the selected niche.

Both creation actions should allow the owner to enter a name and optionally provide an initial idea or instructions.

Research retains the previously specified intelligent discovery workflow. It accepts optional instructions and can automatically create appropriate franchises, projects and nested records after verification.

When a Franchise is selected, display:

- Create Subproject
- Create Subfranchise
- Research My Idea
- Check Communications
- Manage Franchise

When an active Project is selected, display:

- Create Subproject
- Create Subfranchise
- Appropriate project research and execution controls.

All manual creation operations must create records directly within the selected parent.

Do not require the owner to navigate elsewhere, create temporary niche folders or manually modify record files.

Manual creation does not imply completed research, external account registration or execution authorization.

Finished Projects remain historical records and may be reopened when additional work is required.

# 4. Franchise ownership versus structural parent

Distinguish a record's immediate structural parent from its owning franchise.

A project may be directly nested inside another project while still belonging to an ancestor franchise.

Determine the owning franchise from the nearest enclosing franchise in the hierarchy.

A project with no franchise ancestor is standalone, even if it contains a franchise as one of its descendants.

A subfranchise maintains its own persistent data, management strategy, communications, finances, history and owned projects.

Its parent franchise may access relevant authorized summaries and coordinate shared strategy, but must not overwrite or double-count the subfranchise's independent records.

Ensure ownership remains correct when records are moved or reorganized.

# 5. Franchise management

Every Franchise, regardless of nesting depth, must have the same intelligent management capabilities.

Research My Idea researches an owner-supplied idea and generates worthwhile actionable work.

Check Communications reviews relevant authorized messages, emails, notifications, assignments and other communications, then creates or updates appropriate projects.

Manage Franchise independently analyzes the franchise's current situation, performance, history, existing work and potential opportunities. It determines the best next actions without requiring additional instructions.

Management actions may create:

- Zero, one or multiple subprojects.
- Zero, one or multiple subfranchises.
- Nested combinations of projects and franchises.

For example, a content franchise may determine that expanding onto another platform justifies establishing a dedicated subfranchise, while producing an individual video only requires a finite subproject.

The AI must also be capable of updating existing records, coordinating related subfranchises, reprioritizing projects and recommending that unnecessary work be paused.

Avoid creating subfranchises merely for organizational convenience when an ordinary project or existing franchise is sufficient.

# 6. Completion and information consolidation

Preserve the distinction between finite work and ongoing operations.

When a standalone Project completes, convert it into a Finished Project while preserving its identity, important data, evidence, links and deliverables.

When a franchise-owned Project completes, consolidate its important information into its owning franchise and remove the temporary active project only after verifying successful preservation.

When a nested Subproject completes, consolidate its results into its immediate surviving parent project and ultimately into the appropriate owning franchise or finished standalone project.

Do not double-count financial results or duplicate completed work during these consolidation steps.

A Franchise does not become complete merely because its parent project completes.

A finite Project containing a Franchise must not be required to wait for that Franchise's indefinite operating lifecycle to finish. Only the finite setup or other explicit project acceptance criteria must be satisfied.

Critically, completing, absorbing, archiving or deleting a project must never accidentally delete an active descendant franchise.

When an account-owned temporary project is removed after completion, safely relocate surviving franchise descendants and any legitimate continuing work to an appropriate surviving ancestor or niche. Preserve their stable IDs, ownership history, original relationships, conversations, files and references.

Record every relocation in the transaction history.

Use transactional, recoverable and idempotent completion operations. Never delete the only copy of important information.

# 7. Filetree and Working Projects panel

Update the primary filetree to display mixed nested Franchises and Projects at every supported depth.

Provide visually distinct icons for:

- Niches and subniches.
- Franchises.
- Active Projects.
- Finished Projects.

Every finite project must display its progress percentage, due date and relevant status indicators.

Franchises should display their operating or management status and useful activity summaries rather than a lifetime completion percentage.

The Working Projects panel must remain scoped to the selected niche, franchise or project and its descendants.

Record-type filters must support Franchises, Projects and Finished Projects independently.

Platform tags, status filters and due-date filters must work throughout mixed nested hierarchies.

Filtering must preserve enough ancestor structure to make matching descendants understandable.

Selecting another record must not interrupt ongoing AI work elsewhere.

# 8. Persistent AI workspaces

Every Franchise and Project, regardless of its nesting depth, must retain its own integrated AI conversations, relevant files, data, instructions, execution context and checkpoints.

Parent managers may coordinate appropriate descendant work, but agents must not receive unrestricted access to unrelated private information simply because records are structurally related.

Preserve the previously specified direct AI runtime integration, independent browser workers, local execution workers, isolated graphical workers, scheduling, resource management and permission controls.

# 9. Required verification

Add automated and realistic integration tests covering:

- Creating standalone projects and franchises from niches.
- Creating subprojects and subfranchises from franchises.
- Creating subprojects and subfranchises from projects.
- Deep mixed nesting without arbitrary depth restrictions.
- Correct nearest-franchise ownership.
- Stable IDs when moving or reorganizing records.
- Circular relationship rejection.
- Scoped filetree and Working Projects panel behavior.
- Platform and record-type filtering across nested records.
- Franchise management generating projects and subfranchises.
- Parent project completion without terminating ongoing franchises.
- Safe relocation of surviving franchises when temporary projects are absorbed.
- Preservation of files, conversations, deadlines, financial records and important links.
- Transaction recovery and duplicate financial entry prevention.
- Migration from the previous Ongoing Account terminology and hierarchy.

Do not merely rename UI labels while leaving the old restrictive data model in place.

Implement the complete revised hierarchy consistently across storage, research, project creation, management, execution, completion, migration and the interface.

Continue the original overhaul using this revised architecture. Preserve all other requirements, complete the relevant tests and merge the verified implementation according to the original delivery instructions.